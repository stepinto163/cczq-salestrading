"""真实服务功能测试入口；父进程负责超时，子进程负责用例及清理。"""
import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def configuration(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value.get("allowWrites", False), bool):
        raise ValueError("allowWrites必须是JSON布尔值true/false，不能使用字符串")
    counterparty = value.get("testCounterparty", {})
    if not isinstance(counterparty, dict) or set(counterparty) - {"institutionId", "contactId"}:
        raise ValueError("testCounterparty仅允许真实institutionId和contactId")
    if bool(counterparty.get("institutionId")) != bool(counterparty.get("contactId")):
        raise ValueError("机构和联系人须成对配置")
    limits = value.setdefault("limits", {})
    for key, minimum, maximum, default in [
        ("sampleRows", 2, 1000, 300), ("maxQuotes", 4, 50, 32),
        ("sqlTimeoutMillis", 500, 15000, 5000), ("runTimeoutSeconds", 30, 3600, 600)]:
        number = limits.setdefault(key, default)
        if type(number) is not int or not minimum <= number <= maximum:
            raise ValueError(f"{key}必须在{minimum}..{maximum}之间")
    if value.get("timezone", "Asia/Shanghai") != "Asia/Shanghai":
        raise ValueError("当前业务日契约只支持Asia/Shanghai")
    if len(value.get("parserCases", [])) > 12:
        raise ValueError("parserCases最多12个代表样本")
    from cgws_ficc_tests.catalog import plan
    plan("functional", value)
    return value


def worker(args, config, directory):
    from cgws_ficc_tests.report import Report
    from cgws_ficc_tests.suite import Suite
    report = Report(directory, args.run_id)
    suite = Suite(config, report, args.profile)
    from cgws_ficc_tests.catalog import plan
    report.plan = [] if args.recover else plan(args.profile, config)
    try:
        if args.recover:
            from cgws_ficc_tests.transport import Gateway
            from cgws_ficc_tests.database import Database
            suite.gateway = Gateway(config["gateway"], config["accounts"]["trader"], report.evidence)
            suite.clients["trader"] = suite.gateway
            suite.ficc = Database(config["databases"]["ficc"], config["limits"]["sqlTimeoutMillis"])
            suite.cleanup_items = json.loads(Path(args.recover).read_text(encoding="utf-8"))
            config["allowWrites"] = True
        else:
            suite.run()
    except Exception as error:
        report.gap("runner", type(error).__name__ + ": " + str(error))
    finally:
        for label, action in (("cleanup", suite.cleanup), ("close", suite.close)):
            try:
                action()
            except Exception as error:
                report.gap(label, type(error).__name__ + ": " + str(error))
        report.complete_plan()
        result = report.save()
        report.close()
    if result["counts"].get("FAIL"):
        return 1
    if result["coverageGaps"] or result["counts"].get("BLOCKED"):
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description="FICC Python 3无界面真实功能测试")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--profile", choices=["read-only", "smoke", "functional"], default="smoke")
    parser.add_argument("--recover", help="只清理指定cleanup.json中由本套件创建的数据")
    parser.add_argument("--run-id", default="HL-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--list-cases", action="store_true", help="输出固定用例清单，不登录、不连接数据库")
    args = parser.parse_args()
    from cgws_ficc_tests.catalog import plan
    if args.list_cases:
        config = configuration(args.config) if args.config else {}
        cases = plan(args.profile, config)
        print(json.dumps({"profile": args.profile, "count": len(cases), "cases": cases}, ensure_ascii=False, indent=2))
        return 0
    if not args.config:
        parser.error("运行需要--config")
    if any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in args.run_id):
        parser.error("run-id只允许字母数字横线下划线")
    args.config = args.config.resolve()
    config = configuration(args.config)
    directory = ROOT / "reports" / args.run_id
    if args.worker:
        return worker(args, config, directory)
    # 操作系统文件锁防止同一工作目录并发运行，进程退出自动释放。
    lock_path = ROOT / "artifacts" / "runner.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            parser.error("已有测试运行，请等待完成")
        command = [sys.executable, "-u", str(Path(__file__).resolve()), "--config", str(args.config),
                   "--profile", args.profile, "--run-id", args.run_id, "--worker"]
        if args.recover:
            command += ["--recover", str(Path(args.recover).resolve())]
        log_path = ROOT / "artifacts" / (args.run_id + ".console.log")
        output = log_path.open("w", encoding="utf-8")
        process = subprocess.Popen(command, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                                   stdout=output, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            result = process.wait(timeout=config["limits"]["runTimeoutSeconds"])
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            process.kill()
            process.wait()
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "INTERRUPTED.txt").write_text("测试超时/中断，结果不完整。使用--recover清理本目录cleanup.json。", encoding="utf-8")
            print("测试已被看门狗终止；须执行--recover核对清理，不能视为通过。")
            return 3
        finally:
            output.close()
    print("Report: " + str(directory / "report.md"))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
