"""新增地区分类/期限档的真实网关回归；只读DM，API创建报价并在结束时清理。"""
import argparse
import json
import time
import uuid
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from pathlib import Path

from psycopg2 import sql
from cgws_ficc_tests.database import Database
from cgws_ficc_tests.transport import Gateway


def condition(field, value, operator="EQ"):
    return {"field": field, "operator": operator, "value": value}


def quote_ids(value):
    if isinstance(value, dict):
        return set().union(*(quote_ids(item) for item in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(quote_ids(item) for item in value)) if value else set()
    if isinstance(value, str):
        return {value.removeprefix("FICC:")}
    return set()


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--scenario", choices=("category", "coupon", "five-filters"), default="category")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    assert config["allowWrites"] and not args.state.exists()
    report = {"passed": False, "realGateway": True, "uiTested": False, "checks": [], "requests": []}
    state = {"quotes": [], "views": [], "previousPreference": None}
    clients = {}
    dm = Database(config["databases"]["dm"], 5000)
    db = Database(config["databases"]["ficc"], 5000)
    today = str(datetime.now(timezone(timedelta(hours=8))).date())

    def save():
        args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def evidence(event):
        if event["kind"] == "requestReply":
            report["requests"].append({"topic": event["topic"], "elapsedMs": event["elapsedMs"],
                                       "code": event["reply"].get("Code"),
                                       "filter": event["request"].get("filter")})

    def check(ok, label):
        assert ok, label
        report["checks"].append(label)

    def write(role, operation, body):
        result = clients[role].data("ficc.quote." + operation, {"quotes": [body]})["results"][0]
        assert result["Code"] == "0000", operation + ": " + result.get("Msg", "")
        return result

    def current(item):
        return clients[item["role"]].data("ficc.quote.get", {"quoteId": item["quoteId"]})["quote"]

    try:
        for role in ("trader", "observer"):
            clients[role] = Gateway(config["gateway"], config["accounts"][role], evidence)
        gateway = clients["trader"]
        for domain in ("quote", "price", "notification"):
            stream = gateway.data("ficc." + domain + ".stream.open", {})
            gateway.subscribe(stream["pushTopic"])
        # 从真实DM验证三个样本的独立预期，不向上游手工补字段。
        samples = {"2228017.IB": ("110000", "GOOD", "Y0_1"),
                   "2280089.IB": ("430000", "AVERAGE", "Y0_1"),
                   "250220.IB": ("110000", "GOOD", "Y7_10")}
        if args.scenario == "five-filters":
            area_rows = dm.rows("SELECT administrative_code, area_name FROM public.area_info WHERE deleted=0 AND administrative_code IS NOT NULL")
            area_names = {}
            for area in area_rows:
                area_names.setdefault(str(area["administrative_code"]), set()).add(area["area_name"])
            dictionary_responses = [gateway.data(topic, {}) for topic in
                ("ficc.quote.dictionary.query", "ficc.price.dictionary.query")]
            for field in ("region", "city", "district"):
                options = dictionary_responses[0]["dictionaries"][field]
                check(options == dictionary_responses[1]["dictionaries"][field], "报价行情同源地区字典-" + field)
                check(all(option["value"] in area_names and option["label"] in area_names[option["value"]]
                          and set(option) == {"value", "label"} for option in options), "地区编码名称来自DM目录且不含债券计数-" + field)
                for response in dictionary_responses:
                    definition = next(item for item in response["filterFields"] if item["field"] == field)
                    check(definition["enumValues"] == options, "字段目录与业务字典一致-" + field)
            report["regionDirectoryCounts"] = {field: len(dictionary_responses[0]["dictionaries"][field])
                                                 for field in ("region", "city", "district")}
            # Other必须有真实城投正例；与既有非城投默认0负例同时验证，不能只断言全空。
            candidates = dm.rows(sql.SQL("SELECT bond_code FROM {} WHERE udic_status=1 "
                "AND udic_administrative_region IN (0,5,17,18) AND deleted=0 AND expired=0 "
                "AND bond_code LIKE %s ORDER BY bond_code LIMIT 600").format(dm.table("onshore_bond_filter")), ("%.IB",))
            chosen = None
            for start in range(0, len(candidates), 100):
                batch = candidates[start:start + 100]
                records = gateway.data("ficc.base.get", {"kind": "SECURITY", "ids": [row["bond_code"] for row in batch]})["records"]
                available = {record["securityId"] for record in records}
                chosen = next((row["bond_code"] for row in batch if row["bond_code"] in available), None)
                if chosen:
                    break
            check(chosen is not None, "真实城投Other正例DM与Base交集")
            samples[chosen] = (None, None, None)
            # 只挑选真实DM和真实Base均存在的存单，不能创建模拟基础资料绕过链路。
            for ncd_type in (2, 999):
                candidates = dm.rows(sql.SQL("SELECT bond_code FROM {} WHERE ncd_type=%s "
                    "AND deleted=0 AND expired=0 AND bond_code LIKE %s ORDER BY bond_code LIMIT 3000")
                    .format(dm.table("onshore_bond_filter")), (ncd_type, "%.IB"))
                chosen = None
                # 先均匀抽取真实候选，避免DM最新20只尚未进入本机STC基础资料而误判整档无数据。
                step = max(1, len(candidates) // 80)
                candidates = candidates[::step] + candidates
                for start in range(0, min(len(candidates), 600), 100):
                    batch = candidates[start:start + 100]
                    records = gateway.data("ficc.base.get", {"kind": "SECURITY",
                        "ids": [row["bond_code"] for row in batch]})["records"]
                    available = {record["securityId"] for record in records}
                    chosen = next((row["bond_code"] for row in batch if row["bond_code"] in available), None)
                    if chosen:
                        break
                check(chosen is not None, "真实存单DM与Base交集-" + str(ncd_type))
                samples[chosen] = (None, None, None)
            # 展望是独立明细表；常用券可能全缺，另取真实关联样本，仍不造数据。
            outlook_candidates = dm.rows("""SELECT DISTINCT f.bond_code FROM public.bond_rating r
                JOIN public.bond_code_convert c ON c.combination_code=r.combination_code
                AND (c.deleted=0 OR c.deleted IS NULL)
                JOIN public.onshore_bond_filter f ON f.bond_uni_code=c.bond_uni_code
                WHERE r.deleted=0 AND r.rating_outlook IN (1,2,3,4,5,6)
                AND f.deleted=0 AND f.expired=0 AND f.bond_code LIKE %s LIMIT 100""", ("%.IB",))
            if outlook_candidates:
                records = gateway.data("ficc.base.get", {"kind": "SECURITY",
                    "ids": [row["bond_code"] for row in outlook_candidates]})["records"]
                available = {record["securityId"] for record in records}
                chosen = next((row["bond_code"] for row in outlook_candidates if row["bond_code"] in available), None)
                if chosen:
                    samples[chosen] = (None, None, None)
        filter_attributes = {}
        report["scenario"] = args.scenario
        report["dmSamples"] = []
        coupon_by_code = {}
        for code, (region, category, bucket) in samples.items():
            rows = dm.rows(sql.SQL("SELECT * FROM {} WHERE bond_code=%s AND deleted=0 AND expired=0 LIMIT 2")
                           .format(dm.table("onshore_bond_filter")), (code,))
            check(len(rows) == 1, "DM唯一样本-" + code)
            row = rows[0]
            regions = dm.regions(row)
            years = float(row["remaining_tenor_day"]) / 365
            if region is not None:
                check(regions.get("region") == region, "DM省份-" + code)
                check((0 <= years < 1) if bucket == "Y0_1" else (7 <= years < 10), "DM期限-" + code)
            if args.scenario == "five-filters":
                from cgws_ficc_tests.five_filter_cases import attributes
                filter_attributes[code] = attributes(dm, row)
            report["dmSamples"].append({"code": code, "region": region, "years": years,
                                        "regionCategory": category, "termBucket": bucket})
            records = gateway.data("ficc.base.get", {"kind": "SECURITY", "ids": [code]})["records"]
            check(len(records) == 1, "真实Base资料-" + code)
            if args.scenario == "coupon":
                coupon_by_code[code] = row["latest_coupon_rate"]
                actual = records[0].get("couponRate")
                check(isinstance(actual, str), "票息保留文本协议-" + code)
                check(Decimal(actual) == coupon_by_code[code], "Base票息等于真实DM百分数-" + code)
                report["dmSamples"][-1].update(dmCoupon=str(coupon_by_code[code]), baseCoupon=actual,
                                                referenceVersion=records[0].get("referenceVersion"))
        contacts = gateway.data("ficc.base.query", {"kind": "CONTACT", "limit": 100})["records"]
        selected = None
        for contact in contacts:
            institution = contact.get("institutionId") or next(iter(contact.get("institutionIds", [])), None)
            if not institution:
                continue
            existing = db.rows(sql.SQL("SELECT id FROM {} WHERE contact_id=%s AND security_id=ANY(%s) "
                                      "AND status IN ('ACTIVE','PENDING_CONFIRM') LIMIT 1")
                               .format(db.table("quotes")), (contact["contactId"], list(samples)))
            if not existing:
                selected = (institution, contact["contactId"])
                break
        assert selected, "没有不会覆盖已有报价的CRM对手"
        previous = gateway.data("ficc.notification.preference.get", {})["preference"]
        switches = ("watchlistEnabled", "filterGroupEnabled", "counterQuoteEnabled", "myBestEnabled")
        state["previousPreference"] = {key: previous[key] for key in switches}
        save()
        gateway.data("ficc.notification.preference.save", {"expectedRevision": previous["revision"],
                     **{key: key == "counterQuoteEnabled" for key in switches}})
        counter_codes = samples if args.scenario == "five-filters" else ["2228017.IB"]
        for role, code, side in [("trader", code, "1") for code in samples] + [("observer", code, "2") for code in counter_codes]:
            item = {"role": role, "code": code, "clientQuoteId": "CATEGORY-" + uuid.uuid4().hex}
            state["quotes"].append(item)
            save()
            result = write(role, "create", {"clientQuoteId": item["clientQuoteId"], "securityId": code,
                "side": side, "quoteType": "1", "yieldType": "1", "price": "2.5123", "quantity": "123",
                "settlType": "2", "tradeDate": today, "institutionId": selected[0], "contactId": selected[1]})
            item["quoteId"] = result["quoteId"]
            save()
            write(role, "confirm", {"quoteId": item["quoteId"], "expectedRevision": current(item)["revision"]})
        fixtures = {item["quoteId"]: item for item in state["quotes"]}
        first = {key for key, item in fixtures.items() if item["code"] == "2228017.IB"}
        deadline = time.monotonic() + 15
        while True:
            rows = gateway.data("ficc.notification.query", {"readState": "ALL", "limit": 1000})["notifications"]
            ready = (set(fixtures) <= quote_ids(rows)) if args.scenario == "five-filters" else any(first <= quote_ids(row) for row in rows)
            if ready:
                break
            assert time.monotonic() < deadline, "真实对价提醒未生成"
            time.sleep(0.25)
        check(True, "真实跨账户对价提醒生成")
        cases = [
            ("region-hit", [condition("regionCategory", "GOOD")], {"2228017.IB", "250220.IB"}),
            ("region-other", [condition("regionCategory", "AVERAGE")], {"2280089.IB"}),
            ("region-miss", [condition("regionCategory", "POOR")], set()),
            ("term-short", [condition("termBucket", "Y0_1")], {"2228017.IB", "2280089.IB"}),
            ("term-long", [condition("termBucket", "Y7_10")], {"250220.IB"}),
            ("term-miss", [condition("termBucket", "Y30P")], set()),
            ("both", [condition("regionCategory", "GOOD"), condition("termBucket", "Y0_1")], {"2228017.IB"}),
            ("multi-bucket", [condition("termBucket", ["Y0_1", "Y7_10"], "IN")], set(samples)),
            ("price-and", [condition("regionCategory", "GOOD"), condition("price", "1", "LT")], set())]
        if args.scenario == "coupon":
            # 预期从真实DM原值独立计算；不手工注入Base资料，不固定写死券的票息。
            cases = []
            boundaries = sorted(set(coupon_by_code.values()))
            assert len(boundaries) >= 2, "需要不同真实票息覆盖边界"
            lower, upper = boundaries[0], boundaries[-1]
            for label, operator, value, predicate in [
                ("coupon-equal", "EQ", str(lower), lambda value: value == lower),
                ("coupon-strict-lower", "GT", str(lower), lambda value: value > lower),
                ("coupon-strict-upper", "LT", str(upper), lambda value: value < upper),
                ("coupon-closed-range", "BETWEEN", [str(lower), str(upper)], lambda value: lower <= value <= upper),
                ("coupon-point-range", "BETWEEN", [str(lower), str(lower)], lambda value: value == lower),
                ("coupon-miss", "GT", str(upper), lambda value: value > upper)]:
                cases.append((label, [condition("couponRate", value, operator)],
                              {code for code, coupon in coupon_by_code.items() if predicate(coupon)}))
        if args.scenario == "five-filters":
            from cgws_ficc_tests.five_filter_cases import cases as five_filter_cases
            cases = five_filter_cases(filter_attributes)
            report["filterAttributes"] = filter_attributes
            report["missingSampleFields"] = [field for field in ("ratingOutlook", "municipalLevel", "district")
                if not any(row.get(field) is not None for row in filter_attributes.values())]
        for label, conditions, codes in cases:
            filters = {"conditions": [condition("securityId", list(samples), "IN")] + conditions}
            wanted = {key for key, item in fixtures.items() if item["code"] in codes}
            reply = gateway.data("ficc.quote.query", {"ownerScope": "VISIBLE", "filter": filters, "limit": 1000})
            check(quote_ids(reply["quotes"]) & fixtures.keys() == wanted, "quote.query-" + label)
            history = gateway.data("ficc.quote.history.search", {"filter": filters, "fromDate": today,
                "toDate": today, "ownerScope": "VISIBLE", "pageNumber": 1, "pageSize": 1000})
            check(quote_ids(history["rows"]) & fixtures.keys() == wanted, "history-" + label)
            for domain, extra in (("quote", {}), ("price", {"mode": "FULL", "rowShape": "QUOTE"}),
                                  ("price", {"mode": "BEST"})):
                view = "CATEGORY-" + uuid.uuid4().hex
                state["views"].append((domain, view))
                save()
                opened = gateway.data("ficc." + domain + ".view.open", {"viewId": view,
                    "ownerScope": "VISIBLE", "pageSize": 1000, "filter": filters, **extra})
                check(quote_ids(opened) & fixtures.keys() == wanted,
                      domain + ".view-" + extra.get("mode", "QUOTE") + "-" + label)
                gateway.data("ficc." + domain + ".view.close", {"viewId": view})
                state["views"].remove((domain, view))
            notices = gateway.data("ficc.notification.query", {"filter": filters, "readState": "ALL", "limit": 1000})
            if args.scenario == "five-filters":
                check(quote_ids(notices["notifications"]) & fixtures.keys() == wanted, "notification-" + label)
            else:
                check(bool(quote_ids(notices["notifications"]) & first) == bool(wanted & first), "notification-" + label)
            view = "CATEGORY-NOTICE-" + uuid.uuid4().hex
            state["views"].append(("notification", view))
            save()
            opened = gateway.data("ficc.notification.view.open", {"viewId": view, "filter": filters,
                "readState": "ALL", "pageSize": 1000})
            if args.scenario == "five-filters":
                check(quote_ids(opened) & fixtures.keys() == wanted, "notification.view-" + label)
            else:
                check(bool(quote_ids(opened) & first) == bool(wanted & first), "notification.view-" + label)
            gateway.data("ficc.notification.view.close", {"viewId": view})
            state["views"].remove(("notification", view))
        if args.scenario == "five-filters":
            for mode in ("FULL", "BEST"):
                for explicit_credit in (False, True):
                    conditions = [condition("securityId", list(samples), "IN"),
                                  condition("ncdType", ["STATE_OWNED"], "IN")]
                    if explicit_credit:
                        conditions.append(condition("productType", ["CREDIT"], "IN"))
                    wanted = set() if explicit_credit else {key for key, item in fixtures.items()
                        if filter_attributes[item["code"]].get("ncdType") == "STATE_OWNED"}
                    view = "FIVE-CREDIT-" + uuid.uuid4().hex
                    state["views"].append(("price", view))
                    save()
                    opened = gateway.data("ficc.price.view.open", {"viewId": view, "mode": mode,
                        **({"rowShape": "QUOTE"} if mode == "FULL" else {}),
                        "ownerScope": "VISIBLE", "pageSize": 1000,
                        "filter": {"market": "CREDIT", "conditions": conditions}})
                    check(quote_ids(opened) & fixtures.keys() == wanted,
                          "信用板块NCD与显式信用筛选-" + mode + "-" + str(explicit_credit))
                    gateway.data("ficc.price.view.close", {"viewId": view})
                    state["views"].remove(("price", view))
        rejected = gateway.request("ficc.quote.query", {"filter": {
            "conditions": [condition("termBucket", "UNKNOWN")]}})
        check(rejected.get("Code") == "1001", "非法期限档拒绝而非忽略")
        report["passed"] = True
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        failures = []
        for domain, view in state["views"]:
            try:
                clients["trader"].data("ficc." + domain + ".view.close", {"viewId": view})
            except Exception as error:
                failures.append(str(error))
        for item in state["quotes"]:
            try:
                if not item.get("quoteId"):
                    found = db.by_client_id(item["clientQuoteId"])
                    if not found:
                        continue
                    item["quoteId"] = found[0]["id"]
                quote = current(item)
                if quote["status"] == "ACTIVE":
                    write(item["role"], "refer", {"quoteId": item["quoteId"], "expectedRevision": quote["revision"]})
                    quote = current(item)
                if quote["status"] != "DELETED":
                    write(item["role"], "delete", {"quoteId": item["quoteId"], "expectedRevision": quote["revision"]})
                item["cleaned"] = True
            except Exception as error:
                failures.append(str(error))
        if state["previousPreference"]:
            try:
                preference = clients["trader"].data("ficc.notification.preference.get", {})["preference"]
                clients["trader"].data("ficc.notification.preference.save", {
                    "expectedRevision": preference["revision"], **state["previousPreference"]})
            except Exception as error:
                failures.append(str(error))
        report["cleanupErrors"] = failures
        report["passed"] = report["passed"] and not failures
        save()
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        for client in clients.values():
            client.close()
        dm.close()
        db.close()
        print(json.dumps({"passed": report["passed"], "checks": len(report["checks"]), "cleanupErrors": failures}))


if __name__ == "__main__":
    run()
