"""历史报价只读延迟检查：固定到达率、有界并发、独立进程看门狗。"""
import argparse
import concurrent.futures
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone


def execute(args):
    config = json.loads(args.config.read_text(encoding='utf-8'))
    spec = importlib.util.spec_from_file_location('history_probe_gateway', args.gateway_script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    account = config['accounts'][args.account]
    clients = []
    local = threading.local()
    report = {'service': args.service, 'readOnly': True, 'days': args.days,
              'requestedTps': args.tps, 'requests': [], 'errors': [], 'thresholdMs': 2000,
              'dataOrigin': args.data_origin, 'expectedCount': args.expected_count}
    today = datetime.now(timezone(timedelta(hours=8))).date()
    started = time.monotonic()

    def query(index, scheduled):
        if not hasattr(local, 'client'):
            raise RuntimeError('工作线程尚未登录')
        body = {'requestId': 'HLP-' + uuid.uuid4().hex,
                'fromDate': str(today - timedelta(days=args.days - 1)), 'toDate': str(today),
                'ownerScope': 'VISIBLE', 'pageNumber': args.page, 'pageSize': 50}
        if args.filter:
            body['filter'] = json.loads(args.filter)
        begin = time.monotonic()
        result = {'index': index, 'requestId': body['requestId'], 'scheduledOffsetMs': scheduled * 1000,
                  'dispatchDelayMs': max(0, (begin - started - scheduled) * 1000)}
        try:
            reply = local.client.request(args.service, 'ficc.quote.history.search', body)
            data = reply.get('Data') or {}
            result.update(code=reply.get('Code'), totalCount=data.get('totalCount'),
                          rows=len(data.get('rows') or []))
        except Exception as error:
            result['errorType'] = type(error).__name__
        result['elapsedMs'] = (time.monotonic() - begin) * 1000
        result['scheduledLatencyMs'] = result['elapsedMs'] + result['dispatchDelayMs']
        return result

    def initialize():
        client = module.ConsoleGateway(timeout=12, gzip_enabled=True)
        client.login(config['gateway']['host'], config['gateway']['port'], account['username'], account['password'])
        local.client = client
        clients.append(client)

    try:
        # 先完成各连接登录；业务请求的计时不混入认证时间。
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers, initializer=initialize) as pool:
            barrier = threading.Barrier(args.workers)
            warm = [pool.submit(lambda: barrier.wait(timeout=20)) for _ in range(args.workers)]
            for future in warm:
                future.result(timeout=25)
            started = time.monotonic()
            futures = []
            for index in range(args.requests):
                scheduled = index / args.tps
                delay = started + scheduled - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                # 禁止积压无限请求；出现严重慢响应就提前结束发送并保留结果。
                if sum(not f.done() for f in futures) >= args.workers:
                    report['errors'].append('并发上限已满，停止新增请求，不降低实际到达率伪造通过')
                    break
                futures.append(pool.submit(query, index, scheduled))
            for future in futures:
                report['requests'].append(future.result(timeout=15))
    except Exception as error:
        report['errors'].append(type(error).__name__)
    finally:
        for client in clients:
            client.disconnect()
        latencies = sorted(r['scheduledLatencyMs'] for r in report['requests'])
        report['completed'] = len(latencies)
        if latencies:
            report['p95Ms'] = latencies[math.ceil(len(latencies) * .95) - 1]
            report['maxMs'] = max(latencies)
            report['over2Seconds'] = sum(v >= 2000 for v in latencies)
        report['passed'] = (len(latencies) == args.requests and not report['errors']
                            and all(r.get('code') == '0000' and r['scheduledLatencyMs'] < 2000
                                    and (args.expected_count is None or r.get('totalCount') == args.expected_count)
                                    for r in report['requests']))
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({k: v for k, v in report.items() if k != 'requests'}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--gateway-script', type=Path, default=Path(__file__).parents[1] / 'ficc-api-client/ficc_console.py')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--service', default='QuoteSvr')
    parser.add_argument('--account', default='trader')
    parser.add_argument('--days', type=int, default=120)
    parser.add_argument('--page', type=int, default=1)
    parser.add_argument('--filter')
    parser.add_argument('--requests', type=int, default=1)
    parser.add_argument('--tps', type=float, default=1)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--expected-count', type=int)
    parser.add_argument('--data-origin', choices=['existing', 'isolated-generated'], default='existing')
    parser.add_argument('--approved-load', action='store_true')
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not (1 <= args.requests <= 100 and 0 < args.tps <= 5 and 1 <= args.workers <= 16 and 1 <= args.days <= 120):
        parser.error('超过本轮允许的短测范围')
    if args.requests > 1 and not args.approved_load:
        parser.error('多请求测试必须先获得压测授权')
    if args.child:
        execute(args)
    else:
        subprocess.run([sys.executable, __file__, *sys.argv[1:], '--child'],
                       timeout=args.requests / args.tps + 55, check=True)


if __name__ == '__main__':
    main()
