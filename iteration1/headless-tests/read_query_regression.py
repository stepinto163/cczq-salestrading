"""历史与直接报价锁外查询的真实网关增量回归；只读DM，API创建报价并在结束时清理。"""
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
    parser.add_argument("--scenario", choices=("read-isolation",), default="read-isolation")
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
            item = {"role": role, "code": code, "clientQuoteId": "READ-QUERY-" + uuid.uuid4().hex}
            state["quotes"].append(item)
            save()
            result = write(role, "create", {"clientQuoteId": item["clientQuoteId"], "securityId": code,
                "side": side, "quoteType": "1", "yieldType": "1", "price": "2.5123", "quantity": "123",
                "settlType": "2", "tradeDate": today, "institutionId": selected[0], "contactId": selected[1]})
            item["quoteId"] = result["quoteId"]
            save()
            write(role, "confirm", {"quoteId": item["quoteId"], "expectedRevision": current(item)["revision"]})
        fixtures = {item["quoteId"]: item for item in state["quotes"]}
        filters = {"conditions": [condition("securityId", list(samples), "IN"), condition("price", "2.5123")]}
        mine = {key for key, item in fixtures.items() if item["role"] == "trader"}
        initial = gateway.data("ficc.quote.query", {"ownerScope": "MINE", "status": ["ACTIVE"], "filter": filters, "limit": 1})
        check(initial["totalCount"] == len(mine), "直接查询MINE计数")
        check(len(initial["quotes"]) == 1 and bool(initial["nextCursor"]), "单行分页及游标")
        untouched = [item for item in state["quotes"] if item["role"] == "trader"
                     and item["quoteId"] != initial["quotes"][0]["quoteId"]][0]
        old = current(untouched)
        write("trader", "update", {"quoteId": untouched["quoteId"], "expectedRevision": old["revision"],
                                  "quantity": "2001"})
        seen = list(initial["quotes"])
        cursor = initial["nextCursor"]
        denied = clients["observer"].request("ficc.quote.query", {"cursor": cursor})
        check(denied.get("Code") == "1007", "他人不能读取分页游标")
        while cursor:
            page = gateway.data("ficc.quote.query", {"cursor": cursor})
            check(page["totalCount"] == len(mine), "后续页计数稳定")
            seen.extend(page["quotes"])
            cursor = page.get("nextCursor")
        check({row["quoteId"] for row in seen} == mine and len(seen) == len(mine), "分页无重复遗漏")
        frozen = next(row for row in seen if row["quoteId"] == untouched["quoteId"])
        check(frozen["revision"] == old["revision"] and frozen["quantity"] == old["quantity"], "更新不改变已捕获分页")
        fresh = gateway.data("ficc.quote.query", {"ownerScope": "MINE", "status": ["ACTIVE"], "filter": filters, "limit": 100})
        changed = next(row for row in fresh["quotes"] if row["quoteId"] == untouched["quoteId"])
        check(changed["quantity"] == "2001" and changed["revision"] != old["revision"], "新查询读取已提交更新")
        visible = gateway.data("ficc.quote.query", {"ownerScope": "VISIBLE", "status": ["ACTIVE"], "filter": filters, "limit": 1000})
        check(quote_ids(visible["quotes"]) & fixtures.keys() == fixtures.keys(), "有效报价跨用户可见")
        history_request = {"fromDate": today, "toDate": today, "ownerScope": "MINE", "filter": filters, "pageSize": 1}
        history = gateway.data("ficc.quote.history.search", history_request)
        expected_count = history["totalCount"]
        check(expected_count >= len(mine), "历史计数包含真实提交报价")
        actual = set()
        for page_no in range(1, expected_count + 1):
            page = gateway.data("ficc.quote.history.search", {**history_request, "pageNumber": page_no})
            check(page["totalCount"] == expected_count, "历史分页计数一致")
            actual |= quote_ids(page["rows"]) & mine
        check(actual == mine, "历史分页包含全部本次报价")
        audit = gateway.data("ficc.quote.history.query", {"quoteId": untouched["quoteId"], "pageSize": 1})
        check(audit["totalCount"] >= 2 and audit["hasMore"], "操作历史数字分页")
        boundary = audit["snapshotRevision"]
        write("trader", "update", {"quoteId": untouched["quoteId"], "expectedRevision": current(untouched)["revision"], "quantity": "2002"})
        older = gateway.data("ficc.quote.history.query", {"quoteId": untouched["quoteId"], "pageSize": 1,
                            "pageNumber": 2, "snapshotRevision": boundary})
        check(older["totalCount"] == audit["totalCount"] and older["snapshotRevision"] == boundary, "操作历史版本边界稳定")
        legacy = gateway.data("ficc.quote.history.query", {"quoteId": untouched["quoteId"], "limit": 1})
        check(bool(legacy["nextCursor"]), "操作历史旧游标协议兼容")
        next_legacy = gateway.data("ficc.quote.history.query", {"cursor": legacy["nextCursor"]})
        check(len(next_legacy["records"]) == 1, "操作历史旧游标续页")
        check(clients["observer"].request("ficc.quote.history.query", {"quoteId": untouched["quoteId"]})["Code"] == "1003", "他人无权读取操作历史")
        invalid = gateway.request("ficc.quote.history.search", {**history_request, "fromDate": "invalid"})
        check(invalid["Code"] == "1001", "非法日期保留校验")
        # 查询错误之后仍走真实修改事务，确认写连接不受影响。
        write("trader", "update", {"quoteId": untouched["quoteId"], "expectedRevision": current(untouched)["revision"], "quantity": "2003"})
        check(current(untouched)["quantity"] == "2003", "查询失败不影响后续写入")
        write("trader", "refer", {"quoteId": untouched["quoteId"], "expectedRevision": current(untouched)["revision"]})
        after = gateway.data("ficc.quote.history.search", {**history_request, "pageSize": 1000})
        check(untouched["quoteId"] in quote_ids(after["rows"]), "撤价后历史仍可查询")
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
