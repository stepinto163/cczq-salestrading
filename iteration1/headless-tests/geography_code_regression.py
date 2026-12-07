"""geographyCode省市区混选的真实网关增量回归；只读DM，API创建报价并在结束时清理。"""
import argparse
import json
import time
import uuid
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
    parser.add_argument("--scenario", choices=("geography",), default="geography")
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
        samples = {code: (None, None, None) for code in config.get("geographySampleSecurityIds",
                   ["2228017.IB", "032680496.IB", "1724005.IB"])}
        dictionaries = gateway.data("ficc.quote.dictionary.query", {})
        geography = next(field for field in dictionaries["filterFields"] if field["field"] == "geographyCode")
        check(geography["operators"] == ["EQ", "IN"], "geographyCode只开放EQ和IN")
        options = {item["value"] for item in geography["enumValues"]}
        check(bool(options), "地区目录真实非空")
        region_by_code = {}
        report["scenario"] = args.scenario
        report["dmSamples"] = []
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
            region_by_code[code] = regions
            report["dmSamples"].append({"code": code, "region": region, "years": years,
                                        "regionCategory": category, "termBucket": bucket})
            records = gateway.data("ficc.base.get", {"kind": "SECURITY", "ids": [code]})["records"]
            check(len(records) == 1, "真实Base资料-" + code)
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
        counter_codes = samples
        for role, code, side in [("trader", code, "1") for code in samples] + [("observer", code, "2") for code in counter_codes]:
            item = {"role": role, "code": code, "clientQuoteId": "GEOGRAPHY-" + uuid.uuid4().hex}
            state["quotes"].append(item)
            save()
            result = write(role, "create", {"clientQuoteId": item["clientQuoteId"], "securityId": code,
                "side": side, "quoteType": "1", "yieldType": "1", "price": "2.5123", "quantity": "123",
                "settlType": "2", "tradeDate": today, "institutionId": selected[0], "contactId": selected[1]})
            item["quoteId"] = result["quoteId"]
            save()
            write(role, "confirm", {"quoteId": item["quoteId"], "expectedRevision": current(item)["revision"]})
        fixtures = {item["quoteId"]: item for item in state["quotes"]}
        deadline = time.monotonic() + 15
        while True:
            rows = gateway.data("ficc.notification.query", {"readState": "ALL", "limit": 1000})["notifications"]
            ready = set(fixtures) <= quote_ids(rows)
            if ready:
                break
            assert time.monotonic() < deadline, "真实对价提醒未生成"
            time.sleep(0.25)
        check(True, "真实跨账户对价提醒生成")
        districts = [(code, fields) for code, fields in region_by_code.items() if fields.get("district")]
        check(len(districts) >= 2, "真实DM至少两个区县正例")
        district = districts[0][1]["district"]
        city = districts[0][1]["city"]
        province = next(fields["region"] for fields in region_by_code.values()
                        if fields.get("region") and fields["region"] != districts[0][1]["region"])
        wanted = {code for code, fields in region_by_code.items()
                  if fields.get("region") == province or fields.get("district") == district}
        check(wanted and wanted != set(samples), "混选包含真实正例和负例")
        check({province, district, city} <= options, "样本编码来自当前Core目录")
        mixed_codes = set(wanted)
        mixed = condition("geographyCode", [province, district], "IN")
        report["regions"] = region_by_code
        report["selection"] = {"province": province, "district": district, "city": city}
        cases = [
            ("mixed-union", [mixed], wanted),
            ("repeated-union", [condition("geographyCode", [province, district, province], "IN")], wanted),
            ("same-field-or", [condition("geographyCode", province), condition("geographyCode", district)], wanted),
            ("district-eq", [condition("geographyCode", district)], {code for code, fields in region_by_code.items() if fields.get("district") == district}),
            ("city-eq", [condition("geographyCode", city)], {code for code, fields in region_by_code.items() if fields.get("city") == city}),
            ("parent-child-overlap", [condition("geographyCode", [city, district], "IN")], {code for code, fields in region_by_code.items() if fields.get("city") == city or fields.get("district") == district}),
            ("price-and", [mixed, condition("price", "1", "LT")], set()),
            ("legacy-cross-level-and", [condition("region", province), condition("district", district)], set()),
            ("old-and-new-intersection", [mixed, condition("district", district)], {code for code, fields in region_by_code.items() if fields.get("district") == district}),
        ]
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
                view = "GEOGRAPHY-" + uuid.uuid4().hex
                state["views"].append((domain, view))
                save()
                opened = gateway.data("ficc." + domain + ".view.open", {"viewId": view,
                    "ownerScope": "VISIBLE", "pageSize": 1000, "filter": filters, **extra})
                check(quote_ids(opened) & fixtures.keys() == wanted,
                      domain + ".view-" + extra.get("mode", "QUOTE") + "-" + label)
                gateway.data("ficc." + domain + ".view.close", {"viewId": view})
                state["views"].remove((domain, view))
            notices = gateway.data("ficc.notification.query", {"filter": filters, "readState": "ALL", "limit": 1000})
            check(quote_ids(notices["notifications"]) & fixtures.keys() == wanted, "notification-" + label)
            view = "GEOGRAPHY-NOTICE-" + uuid.uuid4().hex
            state["views"].append(("notification", view))
            save()
            opened = gateway.data("ficc.notification.view.open", {"viewId": view, "filter": filters,
                "readState": "ALL", "pageSize": 1000})
            check(quote_ids(opened) & fixtures.keys() == wanted, "notification.view-" + label)
            gateway.data("ficc.notification.view.close", {"viewId": view})
            state["views"].remove(("notification", view))
        for operator, value in [("IN", []), ("IN", [130000]), ("EQ", "999999"), ("CONTAINS", "130"), ("EXISTS", True)]:
            rejected = gateway.request("ficc.quote.query", {"filter": {"conditions": [condition("geographyCode", value, operator)]}})
            check(rejected.get("Code") == "1001", "非法混选拒绝-" + operator + str(value))
        # 保存旧结构subgroups后回查，验证不会丢失新条件；同步到提醒后按该组查询。
        group = gateway.data("ficc.filterGroup.save", {"name": "GEO-" + uuid.uuid4().hex,
                    "scope": "MARKET", "market": "CREDIT", "subgroups": [{"conditions": [mixed]}]})["filterGroup"]
        state["group"] = group
        save()
        queried = gateway.data("ficc.filterGroup.query", {"scope": "MARKET", "market": "CREDIT"})["filterGroups"]
        stored = next(item for item in queried if item["filterGroupId"] == group["filterGroupId"])
        check(stored["subgroups"][0]["conditions"][0]["value"] == [province, district], "共享组保存读取保留混选")
        expected = {key for key,item in fixtures.items() if item["code"] in mixed_codes}
        shared_filter = {"filterGroupIds": [group["filterGroupId"]], "conditions": [condition("securityId", list(samples), "IN")]}
        check(quote_ids(gateway.data("ficc.quote.query", {"filter": shared_filter, "limit": 1000})) & fixtures.keys() == expected, "报价通过共享组混选")
        deadline = time.monotonic() + 15
        while True:
            reply = gateway.request("ficc.notification.query", {"filter": shared_filter, "readState": "ALL", "limit": 1000})
            if reply.get("Code") == "0000":
                check(quote_ids(reply["Data"]) & fixtures.keys() == expected, "提醒通过同步共享组混选")
                break
            assert time.monotonic() < deadline, "共享组未同步到提醒服务"
            time.sleep(0.25)
        rejected = gateway.request("ficc.quote.query", {"filter": {
            "conditions": [condition("termBucket", "UNKNOWN")]}})
        check(rejected.get("Code") == "1001", "非法期限档拒绝而非忽略")
        report["passed"] = True
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        failures = []
        if state.get("group"):
            try:
                gateway.data("ficc.filterGroup.delete", {"filterGroupId": state["group"]["filterGroupId"], "expectedRevision": state["group"]["revision"]})
                state["groupDeleted"] = True
            except Exception as error:
                failures.append(str(error))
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
