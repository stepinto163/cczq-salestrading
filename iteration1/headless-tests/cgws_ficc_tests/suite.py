"""按页面业务契约组织真实链路用例；失败不中断证据保存和清理。"""
import copy
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from .database import Database, decode, json_default
from .oracle import values, matches, choose_samples, product_type
from .report import Blocked
from .transport import Gateway
from .catalog import filter_plan, PAGES
from .recent_cases import RecentCases
from .five_filter_cases import attributes as extended_attributes


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def condition(field, operator, value):
    return {"field": field, "operator": operator, "value": value}


QUOTE_FILTER_FIELDS = {"price", "quantity", "side", "quoteType", "yieldType", "settlType", "urgent", "recommended", "whole", "oco", "packing",
                       "bidPrice", "offerPrice", "bidQuantity", "offerQuantity"}


def quote_filter_values(quote):
    result = {key: quote.get(key) for key in QUOTE_FILTER_FIELDS}
    result["price"] = Decimal(quote["price"])
    result["quantity"] = Decimal(quote["quantity"])
    for prefix, side in (("bid", "1"), ("offer", "2")):
        result[prefix + "Price"] = result["price"] if quote["side"] == side else None
        result[prefix + "Quantity"] = result["quantity"] if quote["side"] == side else None
    return result


class Suite(RecentCases):
    def __init__(self, configuration, report, profile):
        self.config = configuration
        self.report = report
        self.profile = profile
        self.gateway = None
        self.dm = None
        self.ficc = None
        self.samples = []
        self.references = {}
        self.fixtures = {}
        self.cleanup_items = []
        self.cleanup_path = report.directory / "cleanup.json"
        self.streams = {}
        self.dictionary = []
        self.clients = {}
        self.today = datetime.now(timezone(timedelta(hours=8))).date()
        self.limits = configuration.get("limits", {})
        self.case = report.case

    def setup(self):
        account = self.config["accounts"]["trader"]
        self.gateway = Gateway(self.config["gateway"], account, self.report.evidence)
        self.clients["trader"] = self.gateway
        self.dm = Database(self.config["databases"]["dm"], self.limits.get("sqlTimeoutMillis", 5000))
        self.ficc = Database(self.config["databases"]["ficc"], self.limits.get("sqlTimeoutMillis", 5000))
        candidates, gaps = self.dm.samples(self.limits.get("sampleRows", 300), self.config.get("sampleSecurityIds", []))
        self.report.gaps.extend({"id": "dm-sample", "status": "BLOCKED", **gap, "reason": gap["reason"]} for gap in gaps)
        desired = min(self.limits.get("maxQuotes", 32) - 2, 4 if self.profile == "smoke" else 10)
        require(desired >= 2, "maxQuotes至少4，以覆盖正反例和生命周期")
        prioritized = choose_samples(candidates, min(len(candidates), desired * 4), self.config.get("sampleSecurityIds", []))
        for offset in range(0, len(prioritized), 50):
            batch = prioritized[offset:offset + 50]
            records = self.api("ficc.base.get", {"kind": "SECURITY", "ids": [str(row["bond_code"]) for row in batch]})["records"]
            self.references.update({row["securityId"]: row for row in records})
        available = [row for row in prioritized if str(row["bond_code"]) in self.references]
        self.samples = choose_samples(available, desired, self.config.get("sampleSecurityIds", []))
        require(len(self.samples) >= 2, "DM与真实Base交集不足2只券，不能构造有效正反例")
        for sample in self.samples:
            sample["_businessDate"] = str(self.today)
            try:
                sample["_expected"] = extended_attributes(self.dm, sample)
            except Exception as error:
                self.report.gap("source.region", "评级/地区独立来源不可读: " + str(error))
            for definition in self.config.get("filterComparisons", []):
                rows = self.dm.rows(definition["sql"], (str(sample["bond_code"]),))
                if len(rows) != 1:
                    self.report.gap("source." + definition["field"], "独立SQL必须返回唯一expected列记录")
                    continue
                sample.setdefault("_expected", {})[definition["field"]] = rows[0]["expected"]
        if self.profile != "read-only":
            self.writes()
            require(self.config["accounts"]["trader"]["username"].casefold() != self.config["accounts"].get("observer", {}).get("username", "").casefold(), "必须配置两个不同测试用户")
            # 真实写入前核查两个账户在样本券上的业务记录，避免去重误撤销既有报价。
            for role in ("trader", "observer"):
                client = self.client(role)
                existing = self.api("ficc.quote.query", {"ownerScope": "MINE", "status": ["ACTIVE", "PENDING_CONFIRM"],
                    "limit": 1, "filter": {"conditions": [condition("securityId", "IN", [str(r["bond_code"]) for r in self.samples])]}}, client)
                if existing.get("quotes"):
                    raise Blocked("样本券存在该测试用户的报价；请使用独立测试账户或更换样本，禁止覆盖")
        self.report.evidence({"kind": "dmSamples", "rows": self.samples})
        # 仅保存数据库标识，不把DSN或密码带到共享摘要。
        metadata = {"selectedBonds": [str(row["bond_code"]) for row in self.samples],
                    "candidateCount": len(candidates), "baseMissingCandidates": len(prioritized) - len(available),
                    "businessDate": str(self.today), "profile": self.profile}
        (self.report.directory / "samples.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    def api(self, topic, request, gateway=None):
        return (gateway or self.gateway).data(topic, request)

    def save_cleanup(self):
        self.cleanup_path.write_text(json.dumps(self.cleanup_items, ensure_ascii=False, indent=2), encoding="utf-8")

    def writes(self):
        if not self.config.get("allowWrites"):
            raise Blocked("allowWrites=false，未创建报价或修改设置")

    def remember(self, kind, identifier, **extra):
        self.cleanup_items.append({"kind": kind, "id": identifier, "done": False, **extra})
        self.save_cleanup()

    def write(self, operation, item, create=False, gateway=None):
        self.writes()
        if operation in ("create", "clone", "unrefer") and sum(
                entry["kind"] == "quote" for entry in self.cleanup_items) >= self.limits.get("maxQuotes", 32):
            raise Blocked("达到本轮创建/还原报价总预算")
        request = {"quotes": [item]}
        if create:
            request["confirmOnCreate"] = True
        result = self.api("ficc.quote." + operation, request, gateway)["results"][0]
        require(result.get("Code") == "0000", f"{operation}: {result}")
        if operation in ("create", "clone", "unrefer"):
            role = next((key for key, client in self.clients.items() if client is (gateway or self.gateway)), "trader")
            self.remember("quote", result["quoteId"], account=role)
        return result

    def create(self, sample, confirmed=True, side="1", quantity="1", gateway=None, flags=None):
        self.writes()
        if sum(item["kind"] == "quote" for item in self.cleanup_items) >= self.limits.get("maxQuotes", 32):
            raise Blocked("达到本轮测试报价上限，不自动扩容")
        client_id = self.report.run_id + "-" + uuid.uuid4().hex[:10]
        # 发出写请求前记下幂等键，超时也可按该键核对是否已创建。
        role = next((key for key, client in self.clients.items() if client is (gateway or self.gateway)), "trader")
        self.remember("pendingCreate", client_id, account=role)
        result = self.write("create", {"clientQuoteId": client_id, "securityId": str(sample["bond_code"]),
            "side": side, "tradeDate": str(self.today), "settlType": "2", "quoteType": "1", "yieldType": "1",
            "price": "2.5000", "quantity": quantity, **self.config.get("testCounterparty", {}), **(flags or {})}, confirmed, gateway)
        next(item for item in self.cleanup_items if item["kind"] == "pendingCreate" and item["id"] == client_id)["done"] = True
        self.save_cleanup()
        return self.get(result["quoteId"], gateway)

    def get(self, quote_id, gateway=None):
        return self.api("ficc.quote.get", {"quoteId": quote_id}, gateway)["quote"]

    def stream(self, domain, gateway=None):
        client = gateway or self.gateway
        key = (id(client), domain)
        if key not in self.streams:
            stream = self.api(f"ficc.{domain}.stream.open", {}, client)
            client.subscribe(stream["pushTopic"])
            self.streams[key] = stream

    def query_page(self, page, conditions, view_id=None, size=200):
        codes = [str(row["bond_code"]) for row in self.samples]
        filters = {"conditions": [condition("securityId", "IN", codes)] + conditions}
        if page == "history":
            request = {"filter": filters, "fromDate": str(self.today), "toDate": str(self.today),
                       "ownerScope": "MINE", "pageNumber": 1, "pageSize": size}
            result = self.api("ficc.quote.history.search", request)
            history_rows = list(result["rows"])
            for number in range(2, (result["totalCount"] + size - 1) // size + 1):
                require(number <= 20, "历史样本超过20页，请缩小范围")
                request["pageNumber"] = number
                history_rows.extend(self.api("ficc.quote.history.search", request)["rows"])
            return [row["quote"] for row in history_rows], result
        domain = "quote" if page == "today" else "price"
        self.stream(domain)
        request = {"viewId": view_id or "HLV-" + uuid.uuid4().hex, "filter": filters, "pageSize": size, "ownerScope": "MINE"}
        if page != "today":
            filters["market"] = "CREDIT" if page.startswith("credit") else "RATE"
            request["mode"] = "BEST" if page.endswith("Best") else "FULL"
            if request["mode"] == "FULL":
                request["rowShape"] = "QUOTE"
        result = self.api(f"ficc.{domain}.view.open", request)
        # 所有分页必须读完再比较集合；不能把首页正确当全量正确。
        rows = result.get("quotes", result.get("books", []))
        total = result["view"]["totalCount"]
        for number in range(2, (total + size - 1) // size + 1):
            require(number <= 20, "样本视图超过20页，缩小测试账户或样本范围")
            data = self.api(f"ficc.{domain}.view.query", {"viewId": request["viewId"], "pageNumber": number, "pageSize": size})
            rows += data.get("quotes", data.get("books", []))
        if not view_id:
            self.api(f"ficc.{domain}.view.close", {"viewId": request["viewId"]})
        return rows, result

    def wait_push(self, expected):
        deadline = time.monotonic() + self.limits.get("pushTimeoutSeconds", 12)
        seen = []
        while time.monotonic() < deadline:
            seen.extend(self.gateway.drain())
            if expected(seen):
                return seen
            time.sleep(0.15)
        raise AssertionError("等待真实订阅推送超时；查询刷新未代替推送验收")

    def reference_tests(self):
        for index, sample in enumerate(self.samples):
            code = f"{index+1:02}"
            reference = self.references[str(sample["bond_code"])]
            def check_identity(sample=sample, reference=reference):
                require(reference["securityId"] == str(sample["bond_code"]), "债券代码不一致")
                require(reference.get("market") == product_type(sample), "Base市场分类与DM业务类别不一致")
            self.case("reference.identity." + code, "基础资料", "代码及市场分类对照DM", check_identity)
            def check_option(sample=sample, reference=reference):
                raw = sample.get("embedded_option")
                actual = reference.get("hasExerciseOption")
                if isinstance(actual, str):
                    actual = actual.lower() == "true"
                require(actual is (raw == 0), f"DM embedded_option={raw}，Base hasExerciseOption={actual}")
            self.case("reference.option." + code, "基础资料", "含权0/不含权1独立核对", check_option)
            def check_maturity(sample=sample, reference=reference):
                if sample.get("maturity_date") is None:
                    raise Blocked("DM到期日为空")
                require(str(reference.get("maturityDate"))[:10] == str(sample["maturity_date"])[:10], "到期日不一致")
            self.case("reference.maturity." + code, "基础资料", "到期日期DM→Base→Quote", check_maturity)
        # 额外来源字段使用独立只读SQL，例如估值明细、最新评级、行权日、发行规模。
        for definition in self.config.get("referenceComparisons", []):
            def compare(definition=definition):
                for sample in self.samples:
                    result = self.dm.rows(definition["sql"], (str(sample["bond_code"]),))
                    if not result:
                        raise Blocked("来源SQL缺少样本记录")
                    require(len(result) == 1, "来源SQL返回多行，不能任取一行")
                    expected = result[0]["expected"]
                    actual = self.references[str(sample["bond_code"])].get(definition["field"])
                    if definition.get("type") == "decimal" and expected is not None and actual is not None:
                        require(abs(Decimal(str(actual)) - Decimal(str(expected))) <= Decimal(definition.get("tolerance", "0.000001")), "数值不同")
                    else:
                        require((None if actual is None else str(actual)) == (None if expected is None else str(expected)), "字段值或缺失语义不同")
            self.case("reference.custom." + definition["field"], "基础资料", definition["field"] + "真实来源对照", compare)

    def create_cohort(self):
        for index, sample in enumerate(self.samples):
            flags = {"urgent": index % 2 == 0, "recommended": index % 2 == 1,
                     "price": str(Decimal("2.5") + Decimal(index)/100), "whole": index % 3 == 0, "oco": index % 3 == 1, "packing": index % 3 == 2}
            quote = self.create(sample, side="1" if index % 2 == 0 else "2", quantity=str(index + 1), flags=flags)
            require(all((Decimal(str(quote.get(key))) == Decimal(value) if key == "price" else quote.get(key) == value) for key, value in flags.items()), "创建时标签在真实响应中丢失")
            self.fixtures[quote["quoteId"]] = {"sample": sample, "quote": quote}
        require(len(self.fixtures) >= 2, "测试报价不足")

    def lifecycle(self):
        self.writes()
        sample = self.samples[0]
        draft = self.create(sample, confirmed=False, flags={"settlType": "1"})
        require(draft["status"] == "PENDING_CONFIRM", "草稿状态不正确")
        require(not self.ficc.history(draft["quoteId"]), "未确认草稿不应进入正式每日历史")
        confirmed = self.write("confirm", {"quoteId": draft["quoteId"], "expectedRevision": draft["revision"]})
        require(confirmed["status"] == "ACTIVE", "确认未生效")
        original_revision = confirmed["revision"]
        updated = self.write("update", {"quoteId": draft["quoteId"], "expectedRevision": original_revision, "quantity": "7", "urgent": True})
        actual = self.get(draft["quoteId"])
        require(Decimal(actual["quantity"]) == 7 and actual["urgent"] is True, "修改未持久化到接口")
        stored = self.eventual(lambda: self.ficc.quote(draft["quoteId"]),
                              lambda row: row is not None and Decimal(str(row["quantity"])) == 7, "异步持久化未追平")
        require(stored is not None and stored["status"] == "ACTIVE" and Decimal(str(stored["quantity"])) == 7, "数据库与接口不一致")
        conflict = self.api("ficc.quote.update", {"quotes": [{"quoteId": draft["quoteId"], "expectedRevision": original_revision, "quantity": "8"}]})["results"][0]
        require(conflict["Code"] == "1004", "旧版本必须拒绝")
        self.write("refer", {"quoteId": draft["quoteId"], "expectedRevision": updated["revision"]})
        referred = self.get(draft["quoteId"])
        require(referred["status"] == "REFERRED", "撤销未生效")
        restored = self.write("unrefer", {"quoteId": draft["quoteId"], "expectedRevision": referred["revision"]})
        require(restored["quoteId"] != draft["quoteId"] and restored["status"] == "ACTIVE", "Unrefer必须返回新有效报价")
        require(self.get(draft["quoteId"])["status"] == "REFERRED", "原记录应保持撤销")
        history = self.eventual(lambda: self.ficc.history(draft["quoteId"]), lambda rows: len(rows) == 1, "历史持久化未完成")
        require(len(history) == 1, "同报价正式历史必须只有最终一行")
        self.write("refer", {"quoteId": restored["quoteId"], "expectedRevision": restored["revision"]})

    def page_tests(self):
        require(self.fixtures, "尚未创建测试报价")
        for page in self.config.get("filterPages", PAGES):
            def check(page=page):
                rows, _ = self.query_page(page, [], size=2)
                expected = {quote_id for quote_id, fixture in self.fixtures.items() if self.in_page(page, fixture["sample"])}
                if page.endswith("Best"):
                    expected_codes = {str(self.fixtures[q]["sample"]["bond_code"]) for q in expected}
                    actual_codes = {row["securityId"] for row in rows}
                    require(expected_codes <= actual_codes, f"最优行情漏券: {expected_codes - actual_codes}")
                else:
                    actual = [row["quoteId"] for row in rows if row.get("quoteId") in self.fixtures]
                    require(len(actual) == len(set(actual)), "分页重复报价")
                    require(set(actual) == expected, f"页面缺失/多出报价: {set(actual) ^ expected}")
                    times = [row.get("quoteTime") if page == "history" else row.get("updateTime") for row in rows]
                    if all(times):
                        require(times == sorted(times, reverse=True), "时间倒序不正确")
            self.case("page." + page, page, "真实报价集合、排序及跨页无重漏", check)

    @staticmethod
    def in_page(page, sample):
        market = product_type(sample)
        return market in ("CREDIT", "NCD") if page.startswith("credit") else market == "RATE" if page.startswith("rate") else True

    def filter_check(self, page, field, operator, expected_value):
        expected_ids = set()
        negatives = set()
        for quote_id, fixture in self.fixtures.items():
            if not self.in_page(page, fixture["sample"]):
                continue
            attrs = values(fixture["sample"])
            quote = fixture["quote"]
            attrs.update(quote_filter_values(quote))
            matched = matches(attrs.get(field), operator, expected_value)
            if field == "municipalLevel" and attrs.get(field) == "Other" and not attrs.get("isMunicipal"):
                matched = False
            (expected_ids if matched else negatives).add(quote_id)
        if not expected_ids or not negatives:
            raise Blocked("样本缺少同页正例或反例，不能将空结果/全命中视为完整筛选验证")
        rows, _ = self.query_page(page, [condition(field, operator, expected_value)])
        if page.endswith("Best"):
            expected_codes = {str(self.fixtures[q]["sample"]["bond_code"]) for q in expected_ids}
            cohort_codes = {str(f["sample"]["bond_code"]) for f in self.fixtures.values()}
            actual_codes = {row["securityId"] for row in rows} & cohort_codes
            require(actual_codes == expected_codes, f"筛选券集不同: actual={sorted(actual_codes)} expected={sorted(expected_codes)}")
        else:
            actual_ids = {row["quoteId"] for row in rows if row.get("quoteId") in self.fixtures}
            require(actual_ids == expected_ids, f"筛选结果不符，漏{len(expected_ids - actual_ids)}，多{len(actual_ids - expected_ids)}")

    def dictionary_contract(self):
        catalog = self.api("ficc.quote.dictionary.query", {})
        self.dictionary = catalog.get("fields", catalog.get("filterFields", []))
        require(self.dictionary, "未识别筛选字典结构")
        self.report.evidence({"kind": "filterContract", "fields": self.dictionary})
        for field in ("remainingYears", "issueYear", "geographyCode", "ncdType", "ratingOutlook", "municipalLevel"):
            require(any(item.get("field") == field for item in self.dictionary), "字典缺少字段：" + field)

    def filter_tests(self):
        for page, field, operator in filter_plan(self.profile, self.config):
            def execute(page=page, field=field, operator=operator):
                definition = next((item for item in self.dictionary if item.get("field") == field), None)
                if definition is None or operator not in definition.get("operators", []):
                    raise Blocked("当前部署字典没有声明此字段/操作符，需核对适用版本")
                candidates = []
                for fixture in self.fixtures.values():
                    attrs = values(fixture["sample"])
                    attrs.update(quote_filter_values(fixture["quote"]))
                    raw = attrs.get(field)
                    for value in sorted(raw) if isinstance(raw, set) else [raw]:
                        if value is not None and value not in candidates:
                            candidates.append(value)
                if not candidates:
                    raise Blocked("真实样本缺少此属性")
                candidates.sort(key=lambda v: (isinstance(v, str), v))
                # 中间边界使范围两侧都有样本；不按每个枚举×每个页面展开。
                pivot = candidates[len(candidates)//2]
                operand = [candidates[0], candidates[-1]] if operator == "IN" else [pivot, pivot] if operator == "BETWEEN" else True if operator == "EXISTS" else pivot
                self.filter_check(page, field, operator, operand)
            self.case(f"filter.{page}.{field}.0.{operator}", page, f"{field} {operator}", execute)

    def combinations(self):
        fixtures = list(self.fixtures.values())
        quantity = Decimal(fixtures[0]["quote"]["quantity"])
        side = fixtures[0]["quote"]["side"]
        checks = [
            ([condition("side", "EQ", side), condition("quantity", "GTE", quantity)],
             {qid for qid, f in self.fixtures.items() if f["quote"]["side"] == side and Decimal(f["quote"]["quantity"]) >= quantity}),
            ([condition("quantity", "IN", [f["quote"]["quantity"] for f in fixtures[:2]])],
             {qid for qid, f in self.fixtures.items() if f in fixtures[:2]}),
            ([condition("quantity", "EQ", f["quote"]["quantity"]) for f in fixtures[:2]],
             {qid for qid, f in self.fixtures.items() if f in fixtures[:2]}),
            ([condition("quantity", "GT", "99999999")], set()),
            ([], set(self.fixtures)),
        ]
        for page in ("today", "history"):
            for predicates, expected in checks:
                rows, _ = self.query_page(page, predicates)
                actual = {row["quoteId"] for row in rows} & set(self.fixtures)
                require(actual == expected, f"{page}组合/清空条件结果不一致，漏{len(expected-actual)}多{len(actual-expected)}")

    def live_updates(self):
        require(self.fixtures, "尚未创建测试报价")
        quote_id, fixture = next(iter(self.fixtures.items()))
        page = "creditAll" if self.in_page("creditAll", fixture["sample"]) else "rateAll"
        best_page = page.replace("All", "Best")
        full_id, best_id = "HL-LIVE-FULL", "HL-LIVE-BEST"
        self.query_page(page, [], full_id)
        self.query_page(best_page, [], best_id)
        self.gateway.drain()
        quote = self.get(quote_id)
        self.write("refer", {"quoteId": quote_id, "expectedRevision": quote["revision"]})
        code = quote["securityId"]
        def has(messages, view, key, identifier):
            return any(v.get("viewId") == view and identifier in v.get(key, [])
                       for item in messages for v in item["message"].get("views", []))
        self.wait_push(lambda messages: has(messages, full_id, "removeIds", quote_id) and has(messages, best_id, "removeIds", code))
        self.gateway.drain()
        referred = self.get(quote_id)
        restored = self.write("unrefer", {"quoteId": quote_id, "expectedRevision": referred["revision"]})
        self.wait_push(lambda messages: has(messages, full_id, "upsertIds", restored["quoteId"]) and has(messages, best_id, "upsertIds", code))
        fixture["quote"] = self.get(restored["quoteId"])
        self.fixtures.pop(quote_id)
        self.fixtures[restored["quoteId"]] = fixture
        self.api("ficc.price.view.close", {"viewId": full_id})
        self.api("ficc.price.view.close", {"viewId": best_id})

    def groups(self):
        self.writes()
        code = str(self.samples[0]["bond_code"])
        market = "RATE" if product_type(self.samples[0]) == "RATE" else "CREDIT"
        for kind in ("watchlist", "filterGroup"):
            request = {"name": self.report.run_id + "-" + kind, "market": market, "scope": "MARKET"}
            if kind == "watchlist":
                request["securities"] = [{"securityId": code}]
            else:
                request["subgroups"] = [{"conditions": [condition("securityId", "EQ", code)]}]
            group = self.api("ficc." + kind + ".save", request)[kind]
            self.remember(kind, group[kind + "Id"])
            queried = self.api("ficc." + kind + ".query", {kind + "Id": group[kind + "Id"]})
            require(any(row[kind + "Id"] == group[kind + "Id"] for row in queried[kind + "s"]), "分组保存后查不到")
            # Notification直接接受Quote的共享ID；同步短暂滞后仅作有界等待。
            deadline = time.monotonic() + self.limits.get("pushTimeoutSeconds", 12)
            while True:
                reply = self.gateway.request("ficc.notification.query", {"filter": {kind + "Ids": [group[kind + "Id"]]}, "limit": 20})
                if reply.get("Code") == "0000":
                    break
                if reply.get("Code") not in ("1002", "1009") or time.monotonic() >= deadline:
                    raise AssertionError("提醒不能使用Quote共享分组ID: " + str(reply))
                time.sleep(0.25)

    def history_dates(self):
        ids = set(self.fixtures)
        yesterday = str(self.today - timedelta(days=1))
        result = self.api("ficc.quote.history.search", {"fromDate": yesterday, "toDate": yesterday, "pageNumber": 1, "pageSize": 200,
                          "filter": {"conditions": [condition("securityId", "IN", [str(s["bond_code"]) for s in self.samples])]}})
        rows = [row["quote"] for row in result["rows"]]
        require(not ids.intersection(row["quoteId"] for row in rows), "昨日范围包含今日新报价")
        for quote_id in ids:
            self.eventual(lambda qid=quote_id: self.ficc.history(qid), lambda rows: len(rows) == 1, "每日历史不是每笔唯一最终记录")

    def parser(self):
        configured = self.config.get("parserCases", [])
        if not configured:
            code = str(self.samples[0]["bond_code"])
            configured = [
                {"text": f"Bid {code} 2.5 1000 T+1", "expected": [
                    {"securityId": code, "side": "1", "price": "2.5", "qty": "1000"}]},
                {"text": f"Ofr {code} 2.6 2000 T+1", "expected": [
                    {"securityId": code, "side": "2", "price": "2.6", "qty": "2000"}]},
                {"text": f"{code} 2.50/2.51 1000/2000 T+1 票面:3.48 中债:2.40", "expected": [
                    {"securityId": code, "side": "1", "price": "2.50", "qty": "1000"},
                    {"securityId": code, "side": "2", "price": "2.51", "qty": "2000"}]},
                {"text": f"{code}, 剩余期限 16.37, 1.925 ofr 10000", "expected": [
                    {"securityId": code, "side": "2", "price": "1.925", "qty": "10000"}]},
            ]
        for case in configured:
            reply = self.api("ficc.quote.accurate.identify", {"content": case["text"]})
            rows = list(reply["Datas"])
            require(len(rows) == len(case["expected"]), "识别行数不同")
            for expected in case["expected"]:
                matched = []
                for index, actual in enumerate(rows):
                    def same(field, value):
                        if field in ("price", "qty"):
                            return actual.get(field) is not None and Decimal(str(actual[field])) == Decimal(str(value))
                        return str(actual.get(field)) == str(value)
                    if all(same(field, value) for field, value in expected.items()):
                        matched.append(index)
                require(bool(matched), "识别缺少预期报价/方向/报量，或将期限票面误作报价：" + str(expected))
                rows.pop(matched[0])

    def recommendation(self):
        code = str(self.samples[0]["bond_code"])
        dates = {"startDate": str(self.today - timedelta(days=7)), "endDate": str(self.today)}
        result = self.api("ficc.recommendation.query", {"securityId": code, **dates})
        require(result["securityId"] == code and all(result[k] == v for k, v in dates.items()), "推荐券或日期范围不一致")
        require(isinstance(result["recommendations"], list) and result.get("scoringVersion"), "推荐结果结构/版本缺失")

    def crm(self):
        data = self.api("ficc.base.query", {"kind": "INSTITUTION", "text": "", "offset": 0, "limit": 10})
        rows = data.get("records", [])
        if not rows:
            raise Blocked("CRM无真实机构，不能检验名称查询")
        row = rows[0]
        identifier = row.get("institutionId")
        require(identifier is not None, "CRM机构缺ID")
        result = self.api("ficc.base.get", {"kind": "INSTITUTION", "ids": [identifier]})
        require(any(item["institutionId"] == identifier for item in result["records"]), "CRM查询和按ID获取不一致")

    def notification(self):
        preference = self.api("ficc.notification.preference.get", {})["preference"]
        require(all(isinstance(preference.get(k), bool) for k in ("watchlistEnabled", "filterGroupEnabled", "counterQuoteEnabled", "myBestEnabled")), "提醒设置字段不完整")
        self.stream("notification")
        view = "HL-NOTIFICATION"
        opened = self.api("ficc.notification.view.open", {"viewId": view, "pageSize": 20, "readState": "ALL"})
        require(isinstance(opened.get("view", {}).get("totalCount"), int), "提醒视图缺总数")
        self.api("ficc.notification.view.close", {"viewId": view})

    def client(self, role):
        if role not in self.clients:
            account = self.config["accounts"].get(role)
            if not account or not account.get("password"):
                raise Blocked("未配置第二测试账户accounts.observer")
            self.clients[role] = Gateway(self.config["gateway"], account, self.report.evidence)
        return self.clients[role]

    def cross_user(self):
        other = self.client("observer")
        quote_id, fixture = next(iter(self.fixtures.items()))
        quote = self.get(quote_id)
        result = self.api("ficc.quote.update", {"quotes": [{"quoteId": quote_id,
            "expectedRevision": quote["revision"], "quantity": "999"}]}, other)["results"][0]
        require(result["Code"] == "1003", "他人修改必须返回FORBIDDEN")
        require(self.get(quote_id)["revision"] == quote["revision"], "被拒绝请求改变了报价版本")
        result = self.api("ficc.quote.query", {"ownerScope": "MINE", "filter": {
            "conditions": [condition("securityId", "EQ", quote["securityId"])]}}, other)
        require(quote_id not in {row["quoteId"] for row in result["quotes"]}, "MINE范围泄漏其他用户报价")

    def notification_triggers(self):
        self.writes()
        other = self.client("observer")
        quote_id, fixture = next(iter(self.fixtures.items()))
        quote = self.get(quote_id)
        opposite = self.create(fixture["sample"], side="2" if quote["side"] == "1" else "1", gateway=other)
        previous = self.api("ficc.notification.preference.get", {})["preference"]
        switches = ["watchlistEnabled", "filterGroupEnabled", "counterQuoteEnabled", "myBestEnabled"]
        self.remember("preference", "trader", values={key: previous[key] for key in switches})
        def save(enabled):
            current = self.api("ficc.notification.preference.get", {})["preference"]
            expected = {key: key == enabled for key in switches}
            self.api("ficc.notification.preference.save", {"expectedRevision": current["revision"], **expected})
            actual = self.api("ficc.notification.preference.get", {})["preference"]
            require(all(actual[key] == value for key, value in expected.items()), "提醒偏好保存不一致")
        def notifications():
            response = self.api("ficc.notification.query", {"limit": 1000, "readState": "ALL"})
            require(not response.get("nextCursor"), "提醒超过单页，需要缩小账户测试数据范围")
            return response["notifications"]
        def wait_for(predicate):
            deadline = time.monotonic() + self.limits.get("pushTimeoutSeconds", 12)
            while True:
                rows = notifications()
                matched = [row for row in rows if predicate(row)]
                if matched:
                    return matched[0]
                if time.monotonic() >= deadline:
                    raise AssertionError("提醒联动未在期限内出现")
                time.sleep(0.2)
        save("counterQuoteEnabled")
        row = wait_for(lambda row: {quote_id, opposite["quoteId"]} <= set(row["quoteIds"]) and
                       any(reason["type"] == "COUNTER_QUOTE" for reason in row["reasons"]))
        snapshots = [snapshot for trigger in row.get("triggers", []) for snapshot in trigger.get("quotes", [])]
        snapshot = next((item for item in snapshots if item["quoteId"] == quote_id), None)
        require(snapshot is not None, "提醒缺少来源报价快照")
        for field in ("urgent", "recommended", "whole", "oco", "packing", "tradeDate", "settlType", "price", "quantity",
                      "netPrice", "dirtyPrice", "maturityYield", "exerciseYield"):
            require(snapshot.get(field) == quote.get(field), "提醒快照字段与源报价不同: " + field)
        for read in (True, False):
            result = self.api("ficc.notification.read", {"notificationIds": [row["notificationId"]], "read": read})
            require(result["results"][0]["Code"] == "0000", "提醒已读变更失败")
            updated = wait_for(lambda item: item["notificationId"] == row["notificationId"] and bool(item.get("readTime")) == read)
            require(updated["userId"] == previous["userId"], "提醒所属用户不一致")
        for enabled in switches:
            save(enabled)
        # 全关必须去掉本轮报价产生的提醒，避免只验证配置存储却不验证行为。
        save(None)
        require(not any(quote_id in item["quoteIds"] for item in notifications()), "关闭全部提醒后仍保留本轮提醒")

    def error_contract(self):
        reply = self.gateway.request("ficc.quote.query", {"filter": {"conditions": [condition("doesNotExist", "EQ", "x")]}})
        require(reply.get("Code") == "1001", "非法条件应明确拒绝，不能静默忽略")
        require(any("\u4e00" <= char <= "\u9fff" for char in str(reply.get("Msg", ""))), "前端错误提示没有中文")
        unknown = "Q-HL-不存在-" + uuid.uuid4().hex
        failed = self.gateway.request("ficc.quote.get", {"quoteId": unknown})
        require(failed.get("Code") != "0000", "不存在的报价应明确失败")
        require(unknown not in failed.get("Msg", ""), "面向用户的错误含内部报价ID")

    def run(self):
        if not self.case("environment.ready", "环境", "真实登录及DM/Base样本准备", self.setup):
            self.report.gap("remaining", "环境前置失败，所有业务用例未执行")
            return
        self.reference_tests()
        self.case("crm.query", "CRM", "机构列表与按ID获取一致", self.crm)
        self.case("dictionary.contract", "字典", "新版筛选字段声明", self.dictionary_contract)
        if self.profile != "read-only":
            self.case("parser.configured", "报价录入/识别", "真实解析字段和交易/结算日期", self.parser)
        self.case("recommendation.contract", "智能推荐", "查询券、日期范围及协议结构", self.recommendation)
        self.case("notification.readiness", "报价提醒", "偏好与真实提醒视图", self.notification)
        self.case("validation.error", "公共错误", "非法条件拒绝及中文提示", self.error_contract)
        if self.profile != "read-only":
            if self.case("fixtures.create", "测试数据", "真实接口创建DM样本报价", self.create_cohort):
                self.case("quote.lifecycle", "报价录入/管理", "草稿、确认、修改、版本冲突、撤销、恢复及落库", self.lifecycle)
                self.page_tests()
                self.case("history.date-range", "历史报价", "日期排除及最终记录唯一性", self.history_dates)
                self.case("market.live", "行情实时更新", "原打开视图撤销移除/恢复新增推送", self.live_updates)
                self.case("groups.shared", "共享分组/提醒", "Quote分组保存及Notification共享ID", self.groups)
                self.case("permissions.cross-user", "用户隔离", "禁止他人修改及MINE范围隔离", self.cross_user)
                self.case("notification.triggers", "报价提醒", "双账户对价触发、已读及偏好切换", self.notification_triggers)
                self.case("filters.combinations", "今日/历史筛选", "跨字段AND、IN多值、空集及清空过滤", self.combinations)
                self.filter_tests()
                self.case("quote.retry", "报价管理", "请求重放幂等", self.retry_case)
                self.case("quote.unrefer-once", "报价管理", "一次还原及六要素去重", self.unrefer_once_case)
                self.case("quote.pending-delete", "历史报价", "未确认删除不入历史；跨日日终另测", self.pending_delete_case)
                self.case("geography.mixed", "地区筛选", "省与异省区县OR", self.geography_case)
                self.case("municipal.other", "城投筛选", "其他必须为城投", self.municipal_case)
                for page in ("today", "history"):
                    for field in ("bondSearchText", "institutionName", "ownerSearchText"):
                        self.case(f"search.{page}.{field}", page, "独立搜索正反例及AND",
                                  lambda p=page, f=field: self.search_case(p, f))
                for kind in ("1", "2", "3"):
                    self.case("market.original." + kind, "最优行情", "原价/计价方式与并列档位",
                              lambda k=kind: self.market_original_case(k))
        for identifier, reason in [
            ("qt.external", "外部QT/FIX会话保持停止；需隔离接入配置与真实报文，未以模拟intake接口替代"),
            ("permissions.extended", "机构代理操作/完整角色授权矩阵需要专门账户配置"),
            ("recovery.day-end", "跨日/重启/主备切换需隔离环境控制，例行运行不改变服务时钟或终止服务"),
            ("reference.extended", "估值/评级文本/行权日/规模需独立来源SQL，未配置项目不视为已验"),
            ("recommendation", "推荐排序/反馈完整业务断言尚未实现"),
            ("parser.calendar", "明+N/节假日需配置独立交易日历与parserCases；基础识别不代替日历验收"),
            ("ui", "无界面模式不验证布局/控件/客户端缓存，交给UI验收")]:
            self.report.gap(identifier, reason, "NOT_IMPLEMENTED" if "尚未实现" in reason else "BLOCKED")

    def cleanup(self):
        if not self.gateway:
            return
        for item in reversed(self.cleanup_items):
            if item["done"]:
                continue
            try:
                client = self.client(item.get("account", "trader"))
                if item["kind"] == "quote":
                    quote = self.get(item["id"], client)
                    if quote["status"] == "ACTIVE":
                        self.write("refer", {"quoteId": item["id"], "expectedRevision": quote["revision"]}, gateway=client)
                        quote = self.get(item["id"], client)
                    if quote["status"] != "DELETED":
                        self.write("delete", {"quoteId": item["id"], "expectedRevision": quote["revision"]}, gateway=client)
                    require(self.get(item["id"], client)["status"] == "DELETED", "清理未生效")
                elif item["kind"] == "preference":
                    current = self.api("ficc.notification.preference.get", {})["preference"]
                    self.api("ficc.notification.preference.save", {"expectedRevision": current["revision"], **item["values"]})
                    restored = self.api("ficc.notification.preference.get", {})["preference"]
                    require(all(restored.get(key) == value for key, value in item["values"].items()), "原提醒偏好恢复不一致")
                elif item["kind"] in ("watchlist", "filterGroup"):
                    kind = item["kind"]
                    groups = self.api("ficc." + kind + ".query", {kind + "Id": item["id"]})[kind + "s"]
                    if groups:
                        self.api("ficc." + kind + ".delete", {kind + "Id": item["id"], "expectedRevision": groups[0]["revision"]})
                elif item["kind"] == "pendingCreate":
                    for row in self.ficc.by_client_id(item["id"]):
                        quote = self.get(row["id"], client)
                        if quote["status"] == "ACTIVE":
                            self.write("refer", {"quoteId": row["id"], "expectedRevision": quote["revision"]}, gateway=client)
                            quote = self.get(row["id"], client)
                        if quote["status"] != "DELETED":
                            self.write("delete", {"quoteId": row["id"], "expectedRevision": quote["revision"]}, gateway=client)
                        require(self.get(row["id"], client)["status"] == "DELETED", "超时创建报价清理未生效")
                else:
                    raise RuntimeError("无法识别清理类型")
                item["done"] = True
            except Exception as error:
                item["error"] = str(error)
                self.report.gap("cleanup." + item["id"], str(error))
            self.save_cleanup()

    def close(self):
        for client in set(self.clients.values()) | ({self.gateway} if self.gateway else set()):
            client.close()
        for database in (self.dm, self.ficc):
            if database:
                database.close()
