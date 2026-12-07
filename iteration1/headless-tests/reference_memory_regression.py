"""资料刷新修复的真实接口回归和有界并发测试；默认单用户只读，混合写入需专用样本。"""
import argparse
import concurrent.futures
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

from cgws_ficc_tests.transport import Gateway


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)] if ordered else None


def run(args):
    started = time.monotonic()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    actors = config.get("loadActors") or [{"accountRole": role} for role in ("trader", "observer")]
    if len(actors) < args.users:
        raise ValueError("配置中的独立测试账号不足，不用重复登录冒充多个用户")
    actors = actors[:args.users]
    names = [config["accounts"][actor["accountRole"]]["username"] for actor in actors]
    if len(set(names)) != args.users:
        raise ValueError("每个并发用户必须使用不同账号")
    if args.mixed and (not config.get("allowWrites") or any(
            not all(actor.get(key) for key in ("securityId", "institutionId", "contactId")) for actor in actors)):
        raise ValueError("混合测试必须允许写入，且每用户配置专用券、机构和联系人")
    args.state.mkdir(parents=True, exist_ok=False)
    login_lock = threading.Lock()
    barrier = threading.Barrier(args.users)
    stop = threading.Event()
    report = {"passed": False, "users": args.users, "cyclesPerUser": args.cycles,
              "mixedWrites": args.mixed, "uiTested": False, "accountsDistinct": True, "loginMode": "sequential-business-concurrent",
              "transport": "python-tcp",
              "requests": [], "actors": [], "errors": [], "cleanupErrors": []}
    lock = threading.Lock()

    def worker(index, actor):
        gateway = None
        quote_id = None
        client_id = "MEMORY-" + uuid.uuid4().hex
        state = {"actorIndex": index, "accountRole": actor["accountRole"],
                 "clientQuoteId": client_id, "quoteId": None, "cleaned": False}
        state_file = args.state / (str(index) + ".json")

        def save():
            state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

        def evidence(event):
            if event["kind"] == "requestReply":
                with lock:
                    report["requests"].append({"actor": index, "topic": event["topic"],
                                               "elapsedMs": event["elapsedMs"],
                                               "requestId": event["request"].get("requestId"),
                                               "code": (event["reply"] or {}).get("Code")})

        def operation(name, body):
            result = gateway.data("ficc.quote." + name, {"quotes": [body]})["results"][0]
            if result["Code"] != "0000":
                raise AssertionError(name + "业务失败：" + result["Code"] + " " + result.get("Msg", ""))
            return result

        def current():
            return gateway.data("ficc.quote.get", {"quoteId": quote_id})["quote"]

        try:
            save()
            # 本脚本测已登录用户的业务并发，不把同时启动30个登录桥接进程当登录容量测试。
            with login_lock:
                gateway = Gateway(config["gateway"], config["accounts"][actor["accountRole"]], evidence)
            for domain in ("quote", "price", "notification"):
                stream = gateway.data("ficc." + domain + ".stream.open", {})
                gateway.subscribe(stream["pushTopic"])
            if args.mixed:
                # 同一用户在此券上有现存报价就拒绝，避免ACTIVE去重影响人工测试数据。
                existing = gateway.data("ficc.quote.query", {"ownerScope": "MINE", "status": ["ACTIVE", "PENDING_CONFIRM"], "limit": 1,
                    "filter": {"conditions": [{"field": "securityId", "operator": "EQ", "value": actor["securityId"]}]}})
                if existing["quotes"]:
                    raise ValueError("专用券已有报价，请更换样本，不覆盖现存数据")
            barrier.wait(timeout=30)
            for cycle in range(args.cycles):
                if stop.is_set():
                    break
                for topic in ("ficc.quote.dictionary.query", "ficc.price.dictionary.query"):
                    dictionary = gateway.data(topic, {})
                    fields = {field["field"] for field in dictionary["filterFields"]}
                    assert {"region", "city", "district", "geographyCode"} <= fields
                filters = config.get("loadFilters", [{"conditions": []}])
                selected = filters[cycle % len(filters)]
                gateway.data("ficc.quote.query", {"ownerScope": "VISIBLE", "filter": selected, "limit": 100})
                gateway.data("ficc.notification.query", {"readState": "ALL", "filter": selected, "limit": 100})
                # 每用户打开真实行情视图后关闭，不把30次登录当业务并发。
                view_id = "MEMORY-VIEW-" + uuid.uuid4().hex
                state["viewId"] = view_id
                save()
                gateway.data("ficc.price.view.open", {"viewId": view_id, "ownerScope": "VISIBLE",
                    "filter": selected, "mode": "BEST", "pageSize": 100})
                gateway.data("ficc.price.view.close", {"viewId": view_id})
                state.pop("viewId", None)
                save()
                if args.mixed:
                    if quote_id is None:
                        state["createAttempted"] = True
                        save()
                        created = operation("create", {"clientQuoteId": client_id, "securityId": actor["securityId"],
                            "side": "1", "quoteType": "1", "yieldType": "1", "price": "2.5123", "quantity": "123",
                            "settlType": "2", "tradeDate": str(datetime.now(timezone(timedelta(hours=8))).date()),
                            "institutionId": actor["institutionId"], "contactId": actor["contactId"]})
                        quote_id = created["quoteId"]
                        state["quoteId"] = quote_id
                        save()
                        operation("confirm", {"quoteId": quote_id, "expectedRevision": current()["revision"]})
                    operation("update", {"quoteId": quote_id, "expectedRevision": current()["revision"],
                                         "quantity": str(124 + cycle)})
                    assert current()["quantity"] == str(124 + cycle)
                time.sleep(args.think_seconds)
            with lock:
                report["actors"].append(index)
        except Exception as error:
            stop.set()
            barrier.abort()
            with lock:
                report["errors"].append({"actor": index, "type": type(error).__name__, "message": str(error)})
        finally:
            if gateway:
                if state.get("viewId"):
                    try:
                        gateway.data("ficc.price.view.close", {"viewId": state["viewId"]})
                    except Exception as error:
                        with lock:
                            report["cleanupErrors"].append({"actor": index, "message": str(error)})
                try:
                    if state.get("createAttempted") and quote_id is None:
                        # 超时不表示创建未执行；通过既有只读数据库规则找回本轮clientQuoteId。
                        from cgws_ficc_tests.database import Database
                        db = Database(config["databases"]["ficc"], 5000)
                        try:
                            found = db.by_client_id(client_id)
                        finally:
                            db.connection.close()
                        if found:
                            quote_id = found[0]["id"]
                            state["quoteId"] = quote_id
                            save()
                    if quote_id:
                        quote = current()
                        if quote["status"] == "ACTIVE":
                            operation("refer", {"quoteId": quote_id, "expectedRevision": quote["revision"]})
                            quote = current()
                        if quote["status"] != "DELETED":
                            operation("delete", {"quoteId": quote_id, "expectedRevision": quote["revision"]})
                    state["cleaned"] = True
                    save()
                except Exception as error:
                    with lock:
                        report["cleanupErrors"].append({"actor": index, "message": str(error)})
                gateway.close()

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.users) as pool:
            list(pool.map(lambda item: worker(*item), enumerate(actors)))
        elapsed = [item["elapsedMs"] for item in report["requests"]]
        report["latencyMs"] = {"p50": percentile(elapsed, .50), "p95": percentile(elapsed, .95),
                               "p99": percentile(elapsed, .99), "max": max(elapsed, default=0)}
        report["passed"] = not report["errors"] and not report["cleanupErrors"] and len(report["actors"]) == args.users
        report["elapsedSeconds"] = round(time.monotonic() - started, 3)
        report["latencyByTopic"] = {}
        for topic in sorted({item["topic"] for item in report["requests"]}):
            samples = [item["elapsedMs"] for item in report["requests"] if item["topic"] == topic]
            report["latencyByTopic"][topic] = {"count": len(samples), "p95": percentile(samples, .95), "max": max(samples)}
        report["functionalPassed"] = report["passed"]
        report["p95LimitMs"] = args.max_p95_ms
        report["slowTopics"] = [topic for topic, values in report["latencyByTopic"].items()
                                if args.max_p95_ms is not None and values["p95"] > args.max_p95_ms]
        report["latencyPassed"] = bool(report["requests"]) and not report["slowTopics"] if args.max_p95_ms is not None else None
        report["passed"] = report["functionalPassed"] and report["latencyPassed"] is not False
        report["capacityAccepted"] = False
        report["capacityNote"] = "接口成功不等于30用户容量验收，须结合刷新窗口、GC、堆上限和约定延迟指标判断"
    finally:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--users", type=int, default=1)
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--think-seconds", type=float, default=2)
    parser.add_argument("--max-seconds", type=int, default=120)
    parser.add_argument("--max-p95-ms", type=float, help="每个接口分别检查P95；不以总体P95掩盖慢接口")
    parser.add_argument("--python-gateway", type=Path, help="兼容旧命令；当前始终使用内置纯Python网关")
    parser.add_argument("--mixed", action="store_true")
    parser.add_argument("--approved-load", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.max_p95_ms is not None and args.max_p95_ms <= 0:
        parser.error("max-p95-ms必须大于0")
    if not 1 <= args.users <= 30 or not 1 <= args.cycles <= 100 or not 1 <= args.think_seconds <= 30 or not 30 <= args.max_seconds <= 900:
        parser.error("users=1..30，cycles=1..100，think-seconds=1..30，max-seconds=30..900")
    if args.users > 2 and not args.approved_load:
        parser.error("先审阅低负载结果，经批准后使用--approved-load提高到30用户；不会自动升级负载")
    if args.worker:
        return run(args)
    command = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"]
    child = subprocess.Popen(command, start_new_session=os.name != "nt")
    try:
        return child.wait(timeout=args.max_seconds)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], check=False, capture_output=True)
        else:
            os.killpg(child.pid, signal.SIGKILL)
        child.wait(timeout=10)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({"passed": False, "watchdogTerminated": True,
            "cleanupRequired": str(args.state), "capacityAccepted": False}, ensure_ascii=False), encoding="utf-8")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
