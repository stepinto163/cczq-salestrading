"""真实报价工作集/多用户锁竞争测试：准备、运行、清理分开，默认不自动增加负载。"""
import argparse
import concurrent.futures
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
from psycopg2 import sql
from cgws_ficc_tests.database import Database


def execute(args):
    config = json.loads(args.config.read_text(encoding="utf-8"))
    assert config["allowWrites"] and args.approved_load
    actors = config["loadActors"][:args.users]
    assert len(actors) == args.users
    assert len({config["accounts"][a["accountRole"]]["username"] for a in actors}) == args.users
    spec = importlib.util.spec_from_file_location("contention_gateway", args.python_gateway)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    day = str(datetime.now(timezone(timedelta(hours=8))).date())
    db = Database(config["databases"]["ficc"], 8000)
    report = {"mode": args.mode, "users": args.users, "requestedQuotes": args.quotes,
              "passed": False, "realGateway": True, "uiTested": False,
              "requests": [], "errors": [], "cleanupErrors": []}
    lock = threading.Lock()
    clients = []

    def connect(actor):
        account = config["accounts"][actor["accountRole"]]
        client = module.ConsoleGateway(timeout=20, gzip_enabled=True)
        client.login(config["gateway"]["host"], config["gateway"]["port"], account["username"], account["password"])
        clients.append(client)
        return client

    def request(client, topic, body, measured=False):
        body = {"requestId": "CT-" + uuid.uuid4().hex, **body}
        started = time.monotonic()
        reply = client.request("QuoteSvr", topic, body)
        if measured:
            with lock:
                report["requests"].append({"topic": topic, "elapsedMs": (time.monotonic() - started) * 1000,
                                           "code": reply.get("Code"), "requestId": body["requestId"]})
        assert reply.get("Code") == "0000", topic + ": " + str(reply.get("Code")) + " " + str(reply.get("Msg"))
        return reply["Data"]

    def write(client, operation, bodies, measured=False):
        results = request(client, "ficc.quote." + operation, {"quotes": bodies}, measured)["results"]
        assert len(results) == len(bodies)
        for result in results:
            assert result["Code"] == "0000", operation + ": " + str(result.get("Msg"))
        return results

    def save():
        temporary = args.state.with_suffix(".writing")
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        temporary.replace(args.state)

    def stored():
        return db.rows(sql.SQL("SELECT id, owner_id, client_id, status, revision, security_id, "
                               "payload->>'priceCalculationStatus' AS calculation_status FROM {} "
                               "WHERE client_id LIKE %s ORDER BY owner_id,id").format(db.table("quotes")),
                       (state["prefix"] + "%",))

    try:
        if args.mode == "prepare":
            assert not args.state.exists(), "不能覆盖未清理的测试台账"
            state = {"prefix": "CT10000-" + uuid.uuid4().hex + "-", "actors": [], "prepared": False, "cleaned": False}
            save()
            seed_client = connect(actors[0])
            requested = config.get("loadSecurityIds")
            if requested:
                base = []
                for start in range(0, len(requested), 100):
                    base.extend(request(seed_client, "ficc.base.get", {"kind": "SECURITY", "ids": requested[start:start + 100]})["records"])
            else:
                base = request(seed_client, "ficc.base.query", {"kind": "SECURITY", "limit": 1000})["records"]
            securities = list(dict.fromkeys(row["securityId"] for row in base if row.get("maturityDate")
                                           and row.get("securityId") and row["maturityDate"] > day))
            per_user = math.ceil(args.quotes / args.users)
            assert len(securities) >= per_user, "实际基础资料候选不足"
            state["securities"] = securities[:per_user]
            # 正常容量测试必须先确认计算服务覆盖，不能把缺券/重试压力当正常场景。
            for security in state["securities"]:
                calculated = seed_client.request("CalSvr", "stc.broker.calbond", {
                    "SecurityID": security, "Value": 0.025123, "CalType": "4",
                    "TradeDate": day.replace("-", ""), "SettlType": "2", "Scale": 4})
                assert calculated.get("Code") == "0000" and (calculated.get("Data") or {}).get("yield") is not None, \
                    "计算服务未覆盖样本，停止准备：" + security + " " + str(calculated.get("Msg"))
            report["calculationPreflightPassed"] = True
            remaining = args.quotes
            for index, actor in enumerate(actors):
                client = seed_client if index == 0 else connect(actor)
                mine = request(client, "ficc.quote.query", {"ownerScope": "MINE", "status": ["ACTIVE", "PENDING_CONFIRM"], "limit": 1})
                assert mine["totalCount"] == 0, "专用账号已有报价，不能覆盖"
                entry = {"role": actor["accountRole"], "ids": []}
                state["actors"].append(entry)
                count = min(per_user, remaining)
                for start in range(0, count, 20):
                    bodies = [{"clientQuoteId": state["prefix"] + str(index) + "-" + str(n),
                               "securityId": securities[n], "side": "1", "quoteType": "1", "yieldType": "1",
                               "price": "2.5123", "quantity": "123", "settlType": "2", "tradeDate": day,
                               "institutionId": actor["institutionId"], "contactId": actor["contactId"]}
                              for n in range(start, min(start + 20, count))]
                    save()
                    created = write(client, "create", bodies)
                    entry["ids"].extend(item["quoteId"] for item in created)
                    save()
                    write(client, "confirm", [{"quoteId": item["quoteId"], "expectedRevision": item["revision"]} for item in created])
                    deadline = time.monotonic() + 60
                    while True:
                        statuses = db.rows(sql.SQL("SELECT payload->>'priceCalculationStatus' AS state FROM {} WHERE id=ANY(%s)")
                                           .format(db.table("quotes")), ([item["quoteId"] for item in created],))
                        if len(statuses) == len(created) and all(row["state"] == "READY" for row in statuses):
                            break
                        assert time.monotonic() < deadline, "报价计算未全部READY，停止正常容量测试准备"
                        time.sleep(.25)
                    time.sleep(0.02)
                remaining -= count
                print(json.dumps({"preparedQuotes": args.quotes - remaining, "accounts": index + 1}), flush=True)
                client.disconnect()
            rows = stored()
            assert len(rows) == args.quotes and all(row["status"] == "ACTIVE" for row in rows)
            state["prepared"] = True
            state["actualQuotes"] = len(rows)
            save()
            report["actualActiveQuotes"] = len(rows)
            report["passed"] = True
        else:
            state = json.loads(args.state.read_text(encoding="utf-8"))
            rows = stored()
            if args.mode == "cleanup":
                # 超时后按唯一前缀从数据库找回已提交的记录，不依赖最后一次响应。
                for index, actor in enumerate(actors):
                    client = connect(actor)
                    prefix = state["prefix"] + str(index) + "-"
                    owned = [row for row in rows if row["client_id"].startswith(prefix) and row["status"] != "DELETED"]
                    for start in range(0, len(owned), 20):
                        batch = owned[start:start + 20]
                        active = [row for row in batch if row["status"] == "ACTIVE"]
                        revised = {item["quoteId"]: item["revision"] for item in write(client, "refer",
                                   [{"quoteId": row["id"], "expectedRevision": str(row["revision"])} for row in active])} if active else {}
                        write(client, "delete", [{"quoteId": row["id"], "expectedRevision": revised.get(row["id"], str(row["revision"]))} for row in batch])
                    client.disconnect()
                    print(json.dumps({"cleanedActor": index + 1, "quotes": len(owned)}), flush=True)
                assert all(row["status"] == "DELETED" for row in stored())
                state["cleaned"] = True
                save()
                report["passed"] = True
            else:
                assert state["prepared"] and not state["cleaned"]
                assert len(rows) == args.quotes and all(row["status"] == "ACTIVE" for row in rows)
                assert all(row["calculation_status"] == "READY" for row in rows), "正常容量测试要求全部报价计算READY"
                report["actualActiveQuotes"] = len(rows)
                for actor in actors:
                    client = connect(actor)
                    request(client, "ficc.price.stream.open", {})
                barrier = threading.Barrier(args.users)
                def worker(index):
                    client = clients[index]
                    identifier = state["actors"][index]["ids"][0]
                    view = None
                    try:
                        barrier.wait(timeout=20)
                        for cycle in range(args.cycles):
                            direct = request(client, "ficc.quote.query", {"ownerScope": "MINE", "status": ["ACTIVE"], "limit": 100}, True)
                            assert direct["totalCount"] == len(state["actors"][index]["ids"]) and direct["quotes"]
                            history = request(client, "ficc.quote.history.search", {"ownerScope": "MINE", "fromDate": day, "toDate": day, "pageSize": 50}, True)
                            assert history["totalCount"] >= len(state["actors"][index]["ids"]) and history["rows"]
                            view = "CT-VIEW-" + uuid.uuid4().hex
                            opened = request(client, "ficc.price.view.open", {"viewId": view, "ownerScope": "VISIBLE", "mode": "BEST", "pageSize": 100,
                                                                  "filter": {"conditions": []}}, True)
                            assert opened["view"]["totalCount"] >= len(state["securities"]) and opened["books"]
                            quote = request(client, "ficc.quote.get", {"quoteId": identifier}, True)["quote"]
                            write(client, "update", [{"quoteId": identifier, "expectedRevision": quote["revision"], "quantity": str(124 + cycle)}], True)
                            request(client, "ficc.price.view.close", {"viewId": view}, True)
                            view = None
                            time.sleep(2)
                    except Exception as error:
                        with lock:
                            report["errors"].append({"actor": index, "message": str(error)})
                    finally:
                        if view:
                            try:
                                request(client, "ficc.price.view.close", {"viewId": view})
                            except Exception as error:
                                with lock:
                                    report["cleanupErrors"].append({"actor": index, "message": str(error)})
                with concurrent.futures.ThreadPoolExecutor(max_workers=args.users) as pool:
                    list(pool.map(worker, range(args.users)))
                report["latencyByTopic"] = {}
                for topic in sorted({row["topic"] for row in report["requests"]}):
                    values = sorted(row["elapsedMs"] for row in report["requests"] if row["topic"] == topic)
                    report["latencyByTopic"][topic] = {"count": len(values), "p95": values[math.ceil(.95 * len(values)) - 1], "max": max(values)}
                report["functionalPassed"] = not report["errors"] and not report["cleanupErrors"]
                report["latencyPassed"] = all(value["p95"] <= 1000 for value in report["latencyByTopic"].values())
                report["passed"] = report["functionalPassed"] and report["latencyPassed"]
                report["capacityAccepted"] = False
    except Exception as error:
        report["errors"].append({"message": str(error)})
        raise
    finally:
        for client in clients:
            client.disconnect()
        db.close()
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({key: report.get(key) for key in ["mode", "passed", "actualActiveQuotes", "errors"]}, ensure_ascii=False), flush=True)
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=["prepare", "run", "cleanup"])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--python-gateway", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--users", type=int, default=30)
    parser.add_argument("--quotes", type=int, default=10000)
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--max-seconds", type=int, default=180)
    parser.add_argument("--approved-load", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.users <= 30 or not 1 <= args.quotes <= 10000 or not 1 <= args.cycles <= 3 or not 30 <= args.max_seconds <= 900:
        parser.error("仅允许1至30用户、最多10000报价、最多3轮、30至900秒看门狗")
    if not args.approved_load:
        parser.error("必须先取得用户压测授权，不自动升级压力")
    if args.worker:
        return execute(args)
    child = subprocess.Popen([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                             start_new_session=os.name != "nt")
    try:
        return child.wait(timeout=args.max_seconds)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(child.pid, signal.SIGKILL)
        child.wait(timeout=10)
        args.report.write_text(json.dumps({"passed": False, "watchdogTerminated": True,
                                          "cleanupRequired": str(args.state)}), encoding="utf-8")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
