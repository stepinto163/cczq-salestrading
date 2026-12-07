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


def scoped_conditions(codes, conditions):
    """保持测试券范围，不把单券条件和全样本IN并成同字段OR。

    输入：本轮允许的券码、用例条件。已有securityId条件必须为范围内的EQ/IN。
    输出：保留已有的精确券条件；没有券条件时才补全样本IN，不修改调用者对象。
    """
    result = copy.deepcopy(conditions)
    security_conditions = [item for item in result if item.get("field") == "securityId"]
    if not security_conditions:
        return [condition("securityId", "IN", list(codes))] + result
    for item in security_conditions:
        operator = item.get("operator")
        value = item.get("value")
        requested = [value] if operator == "EQ" else value
        require(operator in ("EQ", "IN") and isinstance(requested, list)
                and all(isinstance(code, str) and code in codes for code in requested),
                "用例券条件必须为本轮样本范围内的EQ/IN，禁止扩大查询范围")
    return result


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
        """测试目的：确认真实登录及数据准备成功
        测试输入：GW地址、trader账户、DM/FICC只读连接、样本预算；写入模式另用observer
        预期输出：登录成功，DM与Base至少2只交集；写入前两个账户在样本券上均无有效或待确认报价
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        payload = {"clientQuoteId": client_id, "securityId": str(sample["bond_code"]),
            "side": side, "tradeDate": str(self.today), "settlType": "2", "quoteType": "1", "yieldType": "1",
            "price": "2.5000", "quantity": quantity, **self.config.get("testCounterparty", {}), **(flags or {})}
        # 净价/全价没有收益率口径；只删除帮助函数的默认值，不纠正显式非法输入。
        if payload["quoteType"] in ("2", "3") and "yieldType" not in (flags or {}):
            payload.pop("yieldType", None)
        result = self.write("create", payload, confirmed, gateway)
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
        filters = {"conditions": scoped_conditions(codes, conditions)}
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
        """测试目的：逐只核对代码/分类、含权、到期日及配置的扩展资料。
        测试输入：真实DM行与Base返回，逐只样本编号形成独立用例。
        预期输出：字段与独立来源一致；每条的具体规则见reference.*清单，缺来源明确阻塞。
        """
        for index, sample in enumerate(self.samples):
            code = f"{index+1:02}"
            reference = self.references[str(sample["bond_code"])]
            def check_identity(sample=sample, reference=reference):
                require(reference["securityId"] == str(sample["bond_code"]), "债券代码不一致")
                require(reference.get("market") == product_type(sample), "Base市场分类与DM业务类别不一致")
            # 用例 ID：reference.identity.01
            # 测试目的：核对基础资料identity，样本/字段01
            # 测试输入：样本01的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.02
            # 测试目的：核对基础资料identity，样本/字段02
            # 测试输入：样本02的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.03
            # 测试目的：核对基础资料identity，样本/字段03
            # 测试输入：样本03的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.04
            # 测试目的：核对基础资料identity，样本/字段04
            # 测试输入：样本04的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.05
            # 测试目的：核对基础资料identity，样本/字段05
            # 测试输入：样本05的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.06
            # 测试目的：核对基础资料identity，样本/字段06
            # 测试输入：样本06的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.07
            # 测试目的：核对基础资料identity，样本/字段07
            # 测试输入：样本07的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.08
            # 测试目的：核对基础资料identity，样本/字段08
            # 测试输入：样本08的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.09
            # 测试目的：核对基础资料identity，样本/字段09
            # 测试输入：样本09的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.identity.10
            # 测试目的：核对基础资料identity，样本/字段10
            # 测试输入：样本10的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            self.case("reference.identity." + code, "基础资料", "代码及市场分类对照DM", check_identity)
            def check_option(sample=sample, reference=reference):
                raw = sample.get("embedded_option")
                actual = reference.get("hasExerciseOption")
                if isinstance(actual, str):
                    actual = actual.lower() == "true"
                require(actual is (raw == 0), f"DM embedded_option={raw}，Base hasExerciseOption={actual}")
            # 用例 ID：reference.option.01
            # 测试目的：核对基础资料option，样本/字段01
            # 测试输入：样本01的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.02
            # 测试目的：核对基础资料option，样本/字段02
            # 测试输入：样本02的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.03
            # 测试目的：核对基础资料option，样本/字段03
            # 测试输入：样本03的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.04
            # 测试目的：核对基础资料option，样本/字段04
            # 测试输入：样本04的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.05
            # 测试目的：核对基础资料option，样本/字段05
            # 测试输入：样本05的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.06
            # 测试目的：核对基础资料option，样本/字段06
            # 测试输入：样本06的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.07
            # 测试目的：核对基础资料option，样本/字段07
            # 测试输入：样本07的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.08
            # 测试目的：核对基础资料option，样本/字段08
            # 测试输入：样本08的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.09
            # 测试目的：核对基础资料option，样本/字段09
            # 测试输入：样本09的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.option.10
            # 测试目的：核对基础资料option，样本/字段10
            # 测试输入：样本10的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            self.case("reference.option." + code, "基础资料", "含权0/不含权1独立核对", check_option)
            def check_maturity(sample=sample, reference=reference):
                if sample.get("maturity_date") is None:
                    raise Blocked("DM到期日为空")
                require(str(reference.get("maturityDate"))[:10] == str(sample["maturity_date"])[:10], "到期日不一致")
            # 用例 ID：reference.maturity.01
            # 测试目的：核对基础资料maturity，样本/字段01
            # 测试输入：样本01的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.02
            # 测试目的：核对基础资料maturity，样本/字段02
            # 测试输入：样本02的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.03
            # 测试目的：核对基础资料maturity，样本/字段03
            # 测试输入：样本03的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.04
            # 测试目的：核对基础资料maturity，样本/字段04
            # 测试输入：样本04的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.05
            # 测试目的：核对基础资料maturity，样本/字段05
            # 测试输入：样本05的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.06
            # 测试目的：核对基础资料maturity，样本/字段06
            # 测试输入：样本06的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.07
            # 测试目的：核对基础资料maturity，样本/字段07
            # 测试输入：样本07的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.08
            # 测试目的：核对基础资料maturity，样本/字段08
            # 测试输入：样本08的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.09
            # 测试目的：核对基础资料maturity，样本/字段09
            # 测试输入：样本09的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：reference.maturity.10
            # 测试目的：核对基础资料maturity，样本/字段10
            # 测试输入：样本10的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置
            # 预期输出：Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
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
            # 用例 ID：reference.custom.<field>（由referenceComparisons逐字段展开）
            # 测试目的：独立来源SQL与真实Base字段对照。
            # 测试输入：field、只读sql、type、tolerance以及每只真实样本券。
            # 预期输出：SQL唯一expected与Base字段相同，decimal误差不超过容差；缺源阻塞、多行失败。
            self.case("reference.custom." + definition["field"], "基础资料", definition["field"] + "真实来源对照", compare)

    def create_cohort(self):
        """测试目的：建立有限的正反例报价集合
        测试输入：最多10只真实DM样本，交替Bid/Ofr，报量1..N，价格2.50起每只加0.01并交替标签
        预期输出：创建响应完整保留价格和标签，至少两条；通过API登记清理，不写DM
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
        for index, sample in enumerate(self.samples):
            flags = {"urgent": index % 2 == 0, "recommended": index % 2 == 1,
                     "price": str(Decimal("2.5") + Decimal(index)/100), "whole": index % 3 == 0, "oco": index % 3 == 1, "packing": index % 3 == 2}
            quote = self.create(sample, side="1" if index % 2 == 0 else "2", quantity=str(index + 1), flags=flags)
            require(all((Decimal(str(quote.get(key))) == Decimal(value) if key == "price" else quote.get(key) == value) for key, value in flags.items()), "创建时标签在真实响应中丢失")
            self.fixtures[quote["quoteId"]] = {"sample": sample, "quote": quote}
        require(len(self.fixtures) >= 2, "测试报价不足")

    def lifecycle(self):
        """测试目的：验证单笔报价完整生命周期和版本控制
        测试输入：草稿→确认→数量7/紧急修改→旧版本再改→Refer→Unrefer
        预期输出：草稿不入历史；确认ACTIVE；旧版本返回1004；撤销REFERRED；还原产生新ACTIVE编号；异步落库后原报价历史仅一行
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """测试目的：六类页面集合、排序和分页无重漏。
        测试输入：本轮报价，pageSize=2，分别读取今日/历史/信用全部/信用最优/利率全部/利率最优。
        预期输出：普通页精确报价集合，最优页包含预期券；信用包括NCD；每页独立计数。
        """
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
            # 用例 ID：page.today
            # 测试目的：核对今日报价集合及分页
            # 测试输入：仅本轮样本券，pageSize=2，逐页读取
            # 预期输出：非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：page.history
            # 测试目的：核对历史报价集合及分页
            # 测试输入：仅本轮样本券，pageSize=2，逐页读取
            # 预期输出：非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：page.creditAll
            # 测试目的：核对信用全部集合及分页
            # 测试输入：仅本轮样本券，pageSize=2，逐页读取
            # 预期输出：非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：page.creditBest
            # 测试目的：核对信用最优集合及分页
            # 测试输入：仅本轮样本券，pageSize=2，逐页读取
            # 预期输出：非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：page.rateAll
            # 测试目的：核对利率全部集合及分页
            # 测试输入：仅本轮样本券，pageSize=2，逐页读取
            # 预期输出：非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            # 用例 ID：page.rateBest
            # 测试目的：核对利率最优集合及分页
            # 测试输入：仅本轮样本券，pageSize=2，逐页读取
            # 预期输出：非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            self.case("page." + page, page, "真实报价集合、排序及跨页无重漏", check)

    @staticmethod
    def in_page(page, sample):
        market = product_type(sample)
        return market in ("CREDIT", "NCD") if page.startswith("credit") else market == "RATE" if page.startswith("rate") else True

    def filter_check(self, page, field, operator, expected_value):
        """测试目的：核对一个具体筛选条件的命中集。
        测试输入：页面、字段、操作符、实际操作数及真实样本属性。
        预期输出：最优页比较券集合，其他页比较报价集合；缺正反例阻塞，差异写入证据。
        """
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
        self.report.evidence({"kind": "filterExpectation", "page": page, "field": field,
                              "operator": operator, "value": expected_value,
                              "expectedQuoteIds": sorted(expected_ids),
                              "actualQuotes": rows, "negativeQuoteIds": sorted(negatives)})
        if page.endswith("Best"):
            expected_codes = {str(self.fixtures[q]["sample"]["bond_code"]) for q in expected_ids}
            cohort_codes = {str(f["sample"]["bond_code"]) for f in self.fixtures.values()}
            actual_codes = {row["securityId"] for row in rows} & cohort_codes
            require(actual_codes == expected_codes, f"筛选券集不同: actual={sorted(actual_codes)} expected={sorted(expected_codes)}")
        else:
            actual_ids = {row["quoteId"] for row in rows if row.get("quoteId") in self.fixtures}
            require(actual_ids == expected_ids, f"筛选结果不符，漏{len(expected_ids - actual_ids)}，多{len(actual_ids - expected_ids)}")

    def dictionary_contract(self):
        """测试目的：核对近期筛选字段协议已部署
        测试输入：ficc.quote.dictionary.query空请求
        预期输出：非空字段目录包含remainingYears、issueYear、geographyCode、ncdType、ratingOutlook、municipalLevel
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
        catalog = self.api("ficc.quote.dictionary.query", {})
        self.dictionary = catalog.get("fields", catalog.get("filterFields", []))
        require(self.dictionary, "未识别筛选字典结构")
        self.report.evidence({"kind": "filterContract", "fields": self.dictionary})
        for field in ("remainingYears", "issueYear", "geographyCode", "ncdType", "ratingOutlook", "municipalLevel"):
            require(any(item.get("field") == field for item in self.dictionary), "字典缺少字段：" + field)

    def filter_tests(self):
        """测试目的：逐页、逐字段、逐操作符验证筛选，不扩大为全量笛卡尔积。
        测试输入：filter_plan登记的各条件，操作数来自真实DM样本及本轮创建报价。
        预期输出：与独立预期集合完全一致，具体边界见case_notes.OPERATOR_NOTES。
        测试前提：同页正反例均存在；字典未声明或缺样本则阻塞。
        """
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
            # 用例 ID：filter.today.productType.0.EQ
            # 测试目的：验证今日报价的productType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；productType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.productType.0.EQ
            # 测试目的：验证历史报价的productType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；productType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.bondSubtype.0.EQ
            # 测试目的：验证今日报价的bondSubtype EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；bondSubtype EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.bondSubtype.0.EQ
            # 测试目的：验证历史报价的bondSubtype EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；bondSubtype EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.ncdType.0.EQ
            # 测试目的：验证今日报价的ncdType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；ncdType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.ncdType.0.EQ
            # 测试目的：验证历史报价的ncdType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；ncdType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.hasExerciseOption.0.EQ
            # 测试目的：验证今日报价的hasExerciseOption EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hasExerciseOption EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.hasExerciseOption.0.EQ
            # 测试目的：验证历史报价的hasExerciseOption EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hasExerciseOption EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.optionType.0.EQ
            # 测试目的：验证今日报价的optionType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；optionType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.optionType.0.EQ
            # 测试目的：验证历史报价的optionType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；optionType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.liquidityGrade.0.EQ
            # 测试目的：验证今日报价的liquidityGrade EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityGrade EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.liquidityGrade.0.EQ
            # 测试目的：验证历史报价的liquidityGrade EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityGrade EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issuerRating.0.EQ
            # 测试目的：验证今日报价的issuerRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issuerRating.0.EQ
            # 测试目的：验证历史报价的issuerRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.bondRating.0.EQ
            # 测试目的：验证今日报价的bondRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；bondRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.bondRating.0.EQ
            # 测试目的：验证历史报价的bondRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；bondRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issuerCbrRating.0.EQ
            # 测试目的：验证今日报价的issuerCbrRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerCbrRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issuerCbrRating.0.EQ
            # 测试目的：验证历史报价的issuerCbrRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerCbrRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.bondCbrRating.0.EQ
            # 测试目的：验证今日报价的bondCbrRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；bondCbrRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.bondCbrRating.0.EQ
            # 测试目的：验证历史报价的bondCbrRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；bondCbrRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.yyRating.0.EQ
            # 测试目的：验证今日报价的yyRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；yyRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.yyRating.0.EQ
            # 测试目的：验证历史报价的yyRating EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；yyRating EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.ratingOutlook.0.EQ
            # 测试目的：验证今日报价的ratingOutlook EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；ratingOutlook EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.ratingOutlook.0.EQ
            # 测试目的：验证历史报价的ratingOutlook EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；ratingOutlook EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.region.0.EQ
            # 测试目的：验证今日报价的region EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；region EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.region.0.EQ
            # 测试目的：验证历史报价的region EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；region EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.city.0.EQ
            # 测试目的：验证今日报价的city EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；city EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.city.0.EQ
            # 测试目的：验证历史报价的city EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；city EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.district.0.EQ
            # 测试目的：验证今日报价的district EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；district EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.district.0.EQ
            # 测试目的：验证历史报价的district EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；district EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.municipalLevel.0.EQ
            # 测试目的：验证今日报价的municipalLevel EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；municipalLevel EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.municipalLevel.0.EQ
            # 测试目的：验证历史报价的municipalLevel EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；municipalLevel EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.isMunicipal.0.EQ
            # 测试目的：验证今日报价的isMunicipal EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isMunicipal EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.isMunicipal.0.EQ
            # 测试目的：验证历史报价的isMunicipal EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isMunicipal EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.isPerpetual.0.EQ
            # 测试目的：验证今日报价的isPerpetual EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isPerpetual EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.isPerpetual.0.EQ
            # 测试目的：验证历史报价的isPerpetual EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isPerpetual EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.isSubordinated.0.EQ
            # 测试目的：验证今日报价的isSubordinated EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isSubordinated EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.isSubordinated.0.EQ
            # 测试目的：验证历史报价的isSubordinated EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isSubordinated EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.isTaxExempt.0.EQ
            # 测试目的：验证今日报价的isTaxExempt EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isTaxExempt EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.isTaxExempt.0.EQ
            # 测试目的：验证历史报价的isTaxExempt EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isTaxExempt EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.isCrossMarket.0.EQ
            # 测试目的：验证今日报价的isCrossMarket EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isCrossMarket EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.isCrossMarket.0.EQ
            # 测试目的：验证历史报价的isCrossMarket EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isCrossMarket EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.isMortgage.0.EQ
            # 测试目的：验证今日报价的isMortgage EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isMortgage EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.isMortgage.0.EQ
            # 测试目的：验证历史报价的isMortgage EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；isMortgage EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.listingStatus.0.EQ
            # 测试目的：验证今日报价的listingStatus EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；listingStatus EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.listingStatus.0.EQ
            # 测试目的：验证历史报价的listingStatus EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；listingStatus EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.listedMarket.0.EQ
            # 测试目的：验证今日报价的listedMarket EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；listedMarket EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.listedMarket.0.EQ
            # 测试目的：验证历史报价的listedMarket EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；listedMarket EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueMethod.0.EQ
            # 测试目的：验证今日报价的issueMethod EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issueMethod EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueMethod.0.EQ
            # 测试目的：验证历史报价的issueMethod EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issueMethod EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.ownershipType.0.EQ
            # 测试目的：验证今日报价的ownershipType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；ownershipType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.ownershipType.0.EQ
            # 测试目的：验证历史报价的ownershipType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；ownershipType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.guaranteeType.0.EQ
            # 测试目的：验证今日报价的guaranteeType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；guaranteeType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.guaranteeType.0.EQ
            # 测试目的：验证历史报价的guaranteeType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；guaranteeType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issuerId.0.EQ
            # 测试目的：验证今日报价的issuerId EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerId EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issuerId.0.EQ
            # 测试目的：验证历史报价的issuerId EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerId EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issuerName.0.EQ
            # 测试目的：验证今日报价的issuerName EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerName EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issuerName.0.EQ
            # 测试目的：验证历史报价的issuerName EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issuerName EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.guarantorName.0.EQ
            # 测试目的：验证今日报价的guarantorName EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；guarantorName EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.guarantorName.0.EQ
            # 测试目的：验证历史报价的guarantorName EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；guarantorName EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.hotTags.0.EQ
            # 测试目的：验证今日报价的hotTags EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hotTags EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.hotTags.0.EQ
            # 测试目的：验证历史报价的hotTags EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hotTags EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.couponRate.0.EQ
            # 测试目的：验证今日报价的couponRate EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；couponRate EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.couponRate.0.EQ
            # 测试目的：验证历史报价的couponRate EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；couponRate EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.EQ
            # 测试目的：验证今日报价的remainingYears EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.EQ
            # 测试目的：验证历史报价的remainingYears EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.EQ
            # 测试目的：验证今日报价的issueYear EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.EQ
            # 测试目的：验证历史报价的issueYear EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.liquidityScore.0.EQ
            # 测试目的：验证今日报价的liquidityScore EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityScore EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.liquidityScore.0.EQ
            # 测试目的：验证历史报价的liquidityScore EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityScore EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.side.0.EQ
            # 测试目的：验证今日报价的side EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；side EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.side.0.EQ
            # 测试目的：验证历史报价的side EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；side EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quoteType.0.EQ
            # 测试目的：验证今日报价的quoteType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；quoteType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quoteType.0.EQ
            # 测试目的：验证历史报价的quoteType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；quoteType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.settlType.0.EQ
            # 测试目的：验证今日报价的settlType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；settlType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.settlType.0.EQ
            # 测试目的：验证历史报价的settlType EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；settlType EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.EQ
            # 测试目的：验证今日报价的quantity EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.EQ
            # 测试目的：验证历史报价的quantity EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.EQ
            # 测试目的：验证今日报价的price EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；price EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.EQ
            # 测试目的：验证历史报价的price EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；price EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.urgent.0.EQ
            # 测试目的：验证今日报价的urgent EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；urgent EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.urgent.0.EQ
            # 测试目的：验证历史报价的urgent EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；urgent EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.recommended.0.EQ
            # 测试目的：验证今日报价的recommended EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；recommended EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.recommended.0.EQ
            # 测试目的：验证历史报价的recommended EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；recommended EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.IN
            # 测试目的：验证今日报价的remainingYears IN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.IN
            # 测试目的：验证历史报价的remainingYears IN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.GT
            # 测试目的：验证今日报价的remainingYears GT筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.GT
            # 测试目的：验证历史报价的remainingYears GT筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.GTE
            # 测试目的：验证今日报价的remainingYears GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.GTE
            # 测试目的：验证历史报价的remainingYears GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.LT
            # 测试目的：验证今日报价的remainingYears LT筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.LT
            # 测试目的：验证历史报价的remainingYears LT筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.LTE
            # 测试目的：验证今日报价的remainingYears LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.LTE
            # 测试目的：验证历史报价的remainingYears LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.BETWEEN
            # 测试目的：验证今日报价的remainingYears BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.BETWEEN
            # 测试目的：验证历史报价的remainingYears BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.IN
            # 测试目的：验证今日报价的issueYear IN筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.IN
            # 测试目的：验证历史报价的issueYear IN筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.GT
            # 测试目的：验证今日报价的issueYear GT筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.GT
            # 测试目的：验证历史报价的issueYear GT筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.GTE
            # 测试目的：验证今日报价的issueYear GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.GTE
            # 测试目的：验证历史报价的issueYear GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.LT
            # 测试目的：验证今日报价的issueYear LT筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.LT
            # 测试目的：验证历史报价的issueYear LT筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.LTE
            # 测试目的：验证今日报价的issueYear LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.LTE
            # 测试目的：验证历史报价的issueYear LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.issueYear.0.BETWEEN
            # 测试目的：验证今日报价的issueYear BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.issueYear.0.BETWEEN
            # 测试目的：验证历史报价的issueYear BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；issueYear BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.IN
            # 测试目的：验证今日报价的quantity IN筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.IN
            # 测试目的：验证历史报价的quantity IN筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.GT
            # 测试目的：验证今日报价的quantity GT筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.GT
            # 测试目的：验证历史报价的quantity GT筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.GTE
            # 测试目的：验证今日报价的quantity GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.GTE
            # 测试目的：验证历史报价的quantity GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.LT
            # 测试目的：验证今日报价的quantity LT筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.LT
            # 测试目的：验证历史报价的quantity LT筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.LTE
            # 测试目的：验证今日报价的quantity LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.LTE
            # 测试目的：验证历史报价的quantity LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.quantity.0.BETWEEN
            # 测试目的：验证今日报价的quantity BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.quantity.0.BETWEEN
            # 测试目的：验证历史报价的quantity BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；quantity BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.IN
            # 测试目的：验证今日报价的price IN筛选
            # 测试输入：真实DM与本轮报价组成样本；price IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.IN
            # 测试目的：验证历史报价的price IN筛选
            # 测试输入：真实DM与本轮报价组成样本；price IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.GT
            # 测试目的：验证今日报价的price GT筛选
            # 测试输入：真实DM与本轮报价组成样本；price GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.GT
            # 测试目的：验证历史报价的price GT筛选
            # 测试输入：真实DM与本轮报价组成样本；price GT，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：只命中严格大于下界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.GTE
            # 测试目的：验证今日报价的price GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；price GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.GTE
            # 测试目的：验证历史报价的price GTE筛选
            # 测试输入：真实DM与本轮报价组成样本；price GTE，操作数=样本属性的中间值作为下界；同时限定本轮样本券
            # 预期输出：命中大于或等于下界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.LT
            # 测试目的：验证今日报价的price LT筛选
            # 测试输入：真实DM与本轮报价组成样本；price LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.LT
            # 测试目的：验证历史报价的price LT筛选
            # 测试输入：真实DM与本轮报价组成样本；price LT，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：只命中严格小于上界的值，不含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.LTE
            # 测试目的：验证今日报价的price LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；price LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.LTE
            # 测试目的：验证历史报价的price LTE筛选
            # 测试输入：真实DM与本轮报价组成样本；price LTE，操作数=样本属性的中间值作为上界；同时限定本轮样本券
            # 预期输出：命中小于或等于上界的值，包含边界。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.price.0.BETWEEN
            # 测试目的：验证今日报价的price BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；price BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.price.0.BETWEEN
            # 测试目的：验证历史报价的price BETWEEN筛选
            # 测试输入：真实DM与本轮报价组成样本；price BETWEEN，操作数=[中间值, 中间值]闭区间；同时限定本轮样本券
            # 预期输出：命中边界值，排除区间外值；验证两端相等仍为有效闭区间。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditAll.productType.0.IN
            # 测试目的：验证信用全部的productType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；productType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditBest.productType.0.IN
            # 测试目的：验证信用最优的productType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；productType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateAll.productType.0.IN
            # 测试目的：验证利率全部的productType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；productType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateBest.productType.0.IN
            # 测试目的：验证利率最优的productType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；productType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditAll.ncdType.0.IN
            # 测试目的：验证信用全部的ncdType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；ncdType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditBest.ncdType.0.IN
            # 测试目的：验证信用最优的ncdType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；ncdType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateAll.ncdType.0.IN
            # 测试目的：验证利率全部的ncdType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；ncdType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateBest.ncdType.0.IN
            # 测试目的：验证利率最优的ncdType IN筛选
            # 测试输入：真实DM与本轮报价组成样本；ncdType IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditAll.hasExerciseOption.0.EQ
            # 测试目的：验证信用全部的hasExerciseOption EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hasExerciseOption EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditBest.hasExerciseOption.0.EQ
            # 测试目的：验证信用最优的hasExerciseOption EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hasExerciseOption EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateAll.hasExerciseOption.0.EQ
            # 测试目的：验证利率全部的hasExerciseOption EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hasExerciseOption EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateBest.hasExerciseOption.0.EQ
            # 测试目的：验证利率最优的hasExerciseOption EQ筛选
            # 测试输入：真实DM与本轮报价组成样本；hasExerciseOption EQ，操作数=样本属性排序后的中间值；同时限定本轮样本券
            # 预期输出：只命中等于指定值的样本；集合属性包含该值即命中。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditAll.liquidityGrade.0.IN
            # 测试目的：验证信用全部的liquidityGrade IN筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityGrade IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditBest.liquidityGrade.0.IN
            # 测试目的：验证信用最优的liquidityGrade IN筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityGrade IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateAll.liquidityGrade.0.IN
            # 测试目的：验证利率全部的liquidityGrade IN筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityGrade IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateBest.liquidityGrade.0.IN
            # 测试目的：验证利率最优的liquidityGrade IN筛选
            # 测试输入：真实DM与本轮报价组成样本；liquidityGrade IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditAll.remainingYears.0.IN
            # 测试目的：验证信用全部的remainingYears IN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.creditBest.remainingYears.0.IN
            # 测试目的：验证信用最优的remainingYears IN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateAll.remainingYears.0.IN
            # 测试目的：验证利率全部的remainingYears IN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.rateBest.remainingYears.0.IN
            # 测试目的：验证利率最优的remainingYears IN筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears IN，操作数=样本属性的最小值与最大值组成列表；同时限定本轮样本券
            # 预期输出：命中列表中任一值，同列表内按OR处理。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.today.remainingYears.0.EXISTS
            # 测试目的：验证今日报价的remainingYears EXISTS筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears EXISTS，操作数=true；同时限定本轮样本券
            # 预期输出：只命中具有该属性的样本，缺失值排除。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            # 用例 ID：filter.history.remainingYears.0.EXISTS
            # 测试目的：验证历史报价的remainingYears EXISTS筛选
            # 测试输入：真实DM与本轮报价组成样本；remainingYears EXISTS，操作数=true；同时限定本轮样本券
            # 预期输出：只命中具有该属性的样本，缺失值排除。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投
            # 测试前提：运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过
            #
            self.case(f"filter.{page}.{field}.0.{operator}", page, f"{field} {operator}", execute)

    def combinations(self):
        """测试目的：验证组合条件逻辑
        测试输入：方向+数量、IN列表、同字段两个EQ、无命中条件及清空条件
        预期输出：跨字段AND，同字段多值OR，空结果和清空过滤符合独立预期集合
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """测试目的：核对已打开视图收到报价撤销及恢复推送
        测试输入：打开原视图，在视图存续期间Refer及Unrefer测试报价
        预期输出：收到原报价移除及恢复新增事件；超时失败，不以重新查询代替推送
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """测试目的：验证报价分组被提醒服务按同一ID引用
        测试输入：创建关注分组及筛选分组，提醒配置引用其ID，再删除分组
        预期输出：Quote读取保留条件，Notification接受共享ID；本次分组进入清理清单
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """测试目的：核对历史日期边界和最终记录唯一性
        测试输入：本次样本当日历史，以及不含当日的日期范围
        预期输出：当日原报价只保留一条最终记录；不含当日范围不返回本次报价
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
        ids = set(self.fixtures)
        yesterday = str(self.today - timedelta(days=1))
        result = self.api("ficc.quote.history.search", {"fromDate": yesterday, "toDate": yesterday, "pageNumber": 1, "pageSize": 200,
                          "filter": {"conditions": [condition("securityId", "IN", [str(s["bond_code"]) for s in self.samples])]}})
        rows = [row["quote"] for row in result["rows"]]
        require(not ids.intersection(row["quoteId"] for row in rows), "昨日范围包含今日新报价")
        for quote_id in ids:
            self.eventual(lambda qid=quote_id: self.ficc.history(qid), lambda rows: len(rows) == 1, "每日历史不是每笔唯一最终记录")

    def parser(self):
        """测试目的：验证真实解析器的方向、价格、报量及干扰数字处理
        测试输入：parserCases黄金样本；默认包含Bid/Ofr单边、2.50/2.51与1000/2000双边、票面3.48和估值2.40干扰、剩余期限16.37与1.925 ofr 10000
        预期输出：每条文本返回精确的预期条数和各字段；双边价量各自对应，期限/票面/估值不能替代报价；配置的日期字段同样逐项比较
        测试前提：当前实际Parser服务可用；节假日日期必须另配独立日历预期，不默认宣称覆盖
        """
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
            self.report.evidence({"kind": "parserExpectation", "input": case["text"],
                                  "expected": case["expected"], "actual": rows})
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
        """测试目的：验证推荐读取协议，不验证推荐排序算法
        测试输入：首只样本券、最近7天日期范围
        预期输出：返回相同券与日期范围、recommendations列表及scoringVersion；空推荐列表允许
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
        code = str(self.samples[0]["bond_code"])
        dates = {"startDate": str(self.today - timedelta(days=7)), "endDate": str(self.today)}
        result = self.api("ficc.recommendation.query", {"securityId": code, **dates})
        require(result["securityId"] == code and all(result[k] == v for k, v in dates.items()), "推荐券或日期范围不一致")
        require(isinstance(result["recommendations"], list) and result.get("scoringVersion"), "推荐结果结构/版本缺失")

    def crm(self):
        """测试目的：核对CRM列表与按ID读取一致
        测试输入：机构列表前10条中的首条真实机构ID
        预期输出：Base按ID获取结果包含该机构；无真实机构则阻塞
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """测试目的：验证提醒偏好和视图可读取
        测试输入：读取偏好、订阅提醒、打开ALL视图后关闭
        预期输出：四个开关均为布尔值，视图totalCount为整数
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """测试目的：验证跨用户修改禁止及MINE隔离
        测试输入：observer尝试修改trader报价，并用MINE查询同券
        预期输出：修改返回1003且版本不变；observer的MINE结果不含trader报价
        测试前提：两个不同且有效的专用测试账户
        """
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
        """测试目的：验证对价提醒、来源快照、已读与关闭行为
        测试输入：observer创建反方向报价；trader切换四类提醒开关、对价提醒已读/未读
        预期输出：出现COUNTER_QUOTE及对应快照；已读状态切换正确；全关后不保留本轮提醒；结束恢复原偏好
        测试前提：两个账户和真实Notification链路；仅对价做触发验证，其他开关仅验证保存
        """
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
        """测试目的：验证非法条件被拒绝且用户提示不泄漏内部报价编号
        测试输入：未知筛选字段，以及随机不存在的报价ID
        预期输出：非法字段返回1001和中文提示；不存在的报价失败，Msg不包含所提交的内部ID
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
        reply = self.gateway.request("ficc.quote.query", {"filter": {"conditions": [condition("doesNotExist", "EQ", "x")]}})
        require(reply.get("Code") == "1001", "非法条件应明确拒绝，不能静默忽略")
        require(any("\u4e00" <= char <= "\u9fff" for char in str(reply.get("Msg", ""))), "前端错误提示没有中文")
        unknown = "Q-HL-不存在-" + uuid.uuid4().hex
        failed = self.gateway.request("ficc.quote.get", {"quoteId": unknown})
        require(failed.get("Code") != "0000", "不存在的报价应明确失败")
        require(unknown not in failed.get("Msg", ""), "面向用户的错误含内部报价ID")

    def run(self):
        # 用例 ID：environment.ready
        # 测试目的：确认真实登录及数据准备成功
        # 测试输入：GW地址、trader账户、DM/FICC只读连接、样本预算；写入模式另用observer
        # 预期输出：登录成功，DM与Base至少2只交集；写入前两个账户在样本券上均无有效或待确认报价
        # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
        #
        if not self.case("environment.ready", "环境", "真实登录及DM/Base样本准备", self.setup):
            self.report.gap("remaining", "环境前置失败，所有业务用例未执行")
            return
        self.reference_tests()
        # 用例 ID：crm.query
        # 测试目的：核对CRM列表与按ID读取一致
        # 测试输入：机构列表前10条中的首条真实机构ID
        # 预期输出：Base按ID获取结果包含该机构；无真实机构则阻塞
        # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
        #
        self.case("crm.query", "CRM", "机构列表与按ID获取一致", self.crm)
        # 用例 ID：dictionary.contract
        # 测试目的：核对近期筛选字段协议已部署
        # 测试输入：ficc.quote.dictionary.query空请求
        # 预期输出：非空字段目录包含remainingYears、issueYear、geographyCode、ncdType、ratingOutlook、municipalLevel
        # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
        #
        self.case("dictionary.contract", "字典", "新版筛选字段声明", self.dictionary_contract)
        if self.profile != "read-only":
            # 用例 ID：parser.configured
            # 测试目的：验证真实解析器的方向、价格、报量及干扰数字处理
            # 测试输入：parserCases黄金样本；默认包含Bid/Ofr单边、2.50/2.51与1000/2000双边、票面3.48和估值2.40干扰、剩余期限16.37与1.925 ofr 10000
            # 预期输出：每条文本返回精确的预期条数和各字段；双边价量各自对应，期限/票面/估值不能替代报价；配置的日期字段同样逐项比较
            # 测试前提：当前实际Parser服务可用；节假日日期必须另配独立日历预期，不默认宣称覆盖
            #
            self.case("parser.configured", "报价录入/识别", "真实解析字段和交易/结算日期", self.parser)
        # 用例 ID：recommendation.contract
        # 测试目的：验证推荐读取协议，不验证推荐排序算法
        # 测试输入：首只样本券、最近7天日期范围
        # 预期输出：返回相同券与日期范围、recommendations列表及scoringVersion；空推荐列表允许
        # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
        #
        self.case("recommendation.contract", "智能推荐", "查询券、日期范围及协议结构", self.recommendation)
        # 用例 ID：notification.readiness
        # 测试目的：验证提醒偏好和视图可读取
        # 测试输入：读取偏好、订阅提醒、打开ALL视图后关闭
        # 预期输出：四个开关均为布尔值，视图totalCount为整数
        # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
        #
        self.case("notification.readiness", "报价提醒", "偏好与真实提醒视图", self.notification)
        # 用例 ID：validation.error
        # 测试目的：验证非法条件被拒绝且用户提示不泄漏内部报价编号
        # 测试输入：未知筛选字段，以及随机不存在的报价ID
        # 预期输出：非法字段返回1001和中文提示；不存在的报价失败，Msg不包含所提交的内部ID
        # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
        #
        self.case("validation.error", "公共错误", "非法条件拒绝及中文提示", self.error_contract)
        if self.profile != "read-only":
            # 用例 ID：fixtures.create
            # 测试目的：建立有限的正反例报价集合
            # 测试输入：最多10只真实DM样本，交替Bid/Ofr，报量1..N，价格2.50起每只加0.01并交替标签
            # 预期输出：创建响应完整保留价格和标签，至少两条；通过API登记清理，不写DM
            # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
            #
            if self.case("fixtures.create", "测试数据", "真实接口创建DM样本报价", self.create_cohort):
                # 用例 ID：quote.lifecycle
                # 测试目的：验证单笔报价完整生命周期和版本控制
                # 测试输入：草稿→确认→数量7/紧急修改→旧版本再改→Refer→Unrefer
                # 预期输出：草稿不入历史；确认ACTIVE；旧版本返回1004；撤销REFERRED；还原产生新ACTIVE编号；异步落库后原报价历史仅一行
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("quote.lifecycle", "报价录入/管理", "草稿、确认、修改、版本冲突、撤销、恢复及落库", self.lifecycle)
                self.page_tests()
                # 用例 ID：history.date-range
                # 测试目的：核对历史日期边界和最终记录唯一性
                # 测试输入：本次样本当日历史，以及不含当日的日期范围
                # 预期输出：当日原报价只保留一条最终记录；不含当日范围不返回本次报价
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("history.date-range", "历史报价", "日期排除及最终记录唯一性", self.history_dates)
                # 用例 ID：market.live
                # 测试目的：核对已打开视图收到报价撤销及恢复推送
                # 测试输入：打开原视图，在视图存续期间Refer及Unrefer测试报价
                # 预期输出：收到原报价移除及恢复新增事件；超时失败，不以重新查询代替推送
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("market.live", "行情实时更新", "原打开视图撤销移除/恢复新增推送", self.live_updates)
                # 用例 ID：groups.shared
                # 测试目的：验证报价分组被提醒服务按同一ID引用
                # 测试输入：创建关注分组及筛选分组，提醒配置引用其ID，再删除分组
                # 预期输出：Quote查询包含保存的分组ID，Notification接受共享ID；本次分组进入清理清单
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("groups.shared", "共享分组/提醒", "Quote分组保存及Notification共享ID", self.groups)
                # 用例 ID：permissions.cross-user
                # 测试目的：验证跨用户修改禁止及MINE隔离
                # 测试输入：observer尝试修改trader报价，并用MINE查询同券
                # 预期输出：修改返回1003且版本不变；observer的MINE结果不含trader报价
                # 测试前提：两个不同且有效的专用测试账户
                #
                self.case("permissions.cross-user", "用户隔离", "禁止他人修改及MINE范围隔离", self.cross_user)
                # 用例 ID：notification.triggers
                # 测试目的：验证对价提醒、来源快照、已读与关闭行为
                # 测试输入：observer创建反方向报价；trader切换四类提醒开关、对价提醒已读/未读
                # 预期输出：出现COUNTER_QUOTE及对应快照；已读状态切换正确；全关后不保留本轮提醒；结束恢复原偏好
                # 测试前提：两个账户和真实Notification链路；仅对价做触发验证，其他开关仅验证保存
                #
                self.case("notification.triggers", "报价提醒", "双账户对价触发、已读及偏好切换", self.notification_triggers)
                # 用例 ID：filters.combinations
                # 测试目的：验证组合条件逻辑
                # 测试输入：方向+数量、IN列表、同字段两个EQ、无命中条件及清空条件
                # 预期输出：跨字段AND，同字段多值OR，空结果和清空过滤符合独立预期集合
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("filters.combinations", "今日/历史筛选", "跨字段AND、IN多值、空集及清空过滤", self.combinations)
                self.filter_tests()
                # 用例 ID：quote.retry
                # 测试目的：验证同requestId重复修改的幂等性
                # 测试输入：同一修改请求将数量设17，使用相同requestId发送两次
                # 预期输出：两次results完全一致，重复调用不增加revision
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("quote.retry", "报价管理", "请求重放幂等", self.retry_case)
                # 用例 ID：quote.unrefer-once
                # 测试目的：验证每条原报价仅恢复一次且恢复参与六要素去重
                # 测试输入：同owner/方向/券/清算速度/真实机构ID/联系人ID：A先Refer，再建B，Unrefer A
                # 预期输出：恢复产生新报价，B变REFERRED；再次Unrefer A返回1005
                # 测试前提：必须配置有效testCounterparty两个ID；缺少则写入前BLOCKED，真实响应六键须非空且一致
                #
                self.case("quote.unrefer-once", "报价管理", "一次还原及六要素去重", self.unrefer_once_case)
                # 用例 ID：quote.pending-delete
                # 测试目的：防止未确认报价删除后污染正式历史
                # 测试输入：创建PENDING_CONFIRM后调用delete并等待持久化
                # 预期输出：数据库状态DELETED，正式每日历史无此报价；不声称覆盖跨日日终
                # 测试前提：真实服务可达，使用专用测试账户和DM真实样本
                #
                self.case("quote.pending-delete", "历史报价", "未确认删除不入历史；跨日日终另测", self.pending_delete_case)
                # 用例 ID：geography.mixed
                # 测试目的：验证省与异省区县混选
                # 测试输入：geographyCode IN [某省代码, 另一省某区县代码]，分别查询今日与历史
                # 预期输出：匹配该省全部样本或指定区县样本，二者OR
                # 测试前提：真实样本包含某省及另一省区县，否则BLOCKED
                #
                self.case("geography.mixed", "地区筛选", "省与异省区县OR", self.geography_case)
                # 用例 ID：municipal.other
                # 测试目的：验证城投其他不能命中非城投
                # 测试输入：今日/历史municipalLevel EQ Other
                # 预期输出：只命中isMunicipal=true且层级Other的样本
                # 测试前提：必须同时有Other层级的城投与非城投正反例
                #
                self.case("municipal.other", "城投筛选", "其他必须为城投", self.municipal_case)
                for page in ("today", "history"):
                    for field in ("bondSearchText", "institutionName", "ownerSearchText"):
                        # 用例 ID：search.today.bondSearchText
                        # 测试目的：核对今日报价独立搜索bondSearchText
                        # 测试输入：securityId EQ首券 AND bondSearchText CONTAINS 首只样本券的代码主体；再换成随机不存在字符串
                        # 预期输出：正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据
                        # 测试前提：样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替
                        #
                        # 用例 ID：search.today.institutionName
                        # 测试目的：核对今日报价独立搜索institutionName
                        # 测试输入：securityId EQ首券 AND institutionName CONTAINS 首条报价的真实机构名称；再换成随机不存在字符串
                        # 预期输出：正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据
                        # 测试前提：样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替
                        #
                        # 用例 ID：search.today.ownerSearchText
                        # 测试目的：核对今日报价独立搜索ownerSearchText
                        # 测试输入：securityId EQ首券 AND ownerSearchText CONTAINS trader登录用户名；再换成随机不存在字符串
                        # 预期输出：正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据
                        # 测试前提：样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替
                        #
                        # 用例 ID：search.history.bondSearchText
                        # 测试目的：核对历史报价独立搜索bondSearchText
                        # 测试输入：securityId EQ首券 AND bondSearchText CONTAINS 首只样本券的代码主体；再换成随机不存在字符串
                        # 预期输出：正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据
                        # 测试前提：样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替
                        #
                        # 用例 ID：search.history.institutionName
                        # 测试目的：核对历史报价独立搜索institutionName
                        # 测试输入：securityId EQ首券 AND institutionName CONTAINS 首条报价的真实机构名称；再换成随机不存在字符串
                        # 预期输出：正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据
                        # 测试前提：样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替
                        #
                        # 用例 ID：search.history.ownerSearchText
                        # 测试目的：核对历史报价独立搜索ownerSearchText
                        # 测试输入：securityId EQ首券 AND ownerSearchText CONTAINS trader登录用户名；再换成随机不存在字符串
                        # 预期输出：正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据
                        # 测试前提：样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替
                        #
                        self.case(f"search.{page}.{field}", page, "独立搜索正反例及AND",
                                  lambda p=page, f=field: self.search_case(p, f))
                for kind in ("1", "2", "3"):
                    # 用例 ID：market.original.1
                    # 测试目的：核对收益率报价原价展示与收益率并列档位
                    # 测试输入：两个用户创建同券同方向、quoteType=1、price=2.5000、settlType=1；净价/全价不传yieldType
                    # 预期输出：MDEntryPx=2.5000，PriceType=3；两条收益率一致、MDPriceLevel相同且为正；没有comparableYield字段
                    # 测试前提：两个不同用户、真实计算服务，期限内返回两条完整行情；结束撤销这两条报价
                    #
                    # 用例 ID：market.original.2
                    # 测试目的：核对净价报价原价展示与收益率并列档位
                    # 测试输入：两个用户创建同券同方向、quoteType=2、price=101.3330、settlType=1；净价/全价不传yieldType
                    # 预期输出：MDEntryPx=101.3330，PriceType=1；两条收益率一致、MDPriceLevel相同且为正；没有comparableYield字段
                    # 测试前提：两个不同用户、真实计算服务，期限内返回两条完整行情；结束撤销这两条报价
                    #
                    # 用例 ID：market.original.3
                    # 测试目的：核对全价报价原价展示与收益率并列档位
                    # 测试输入：两个用户创建同券同方向、quoteType=3、price=103.8934、settlType=1；净价/全价不传yieldType
                    # 预期输出：MDEntryPx=103.8934，PriceType=2；两条收益率一致、MDPriceLevel相同且为正；没有comparableYield字段
                    # 测试前提：两个不同用户、真实计算服务，期限内返回两条完整行情；结束撤销这两条报价
                    #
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
