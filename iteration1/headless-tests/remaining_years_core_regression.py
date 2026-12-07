"""期限筛选增量回归：真实GW登录、历史分页和DM口径核对；不写业务数据。"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import uuid


def matches(years, operator, value):
    if years is None or not math.isfinite(years):
        return False
    if operator == 'BETWEEN':
        return float(value[0]) <= years <= float(value[1])
    if operator == 'IN':
        return years in [float(item) for item in value]
    expected = float(value)
    return {'EQ': years == expected, 'GT': years > expected, 'GTE': years >= expected,
            'LT': years < expected, 'LTE': years <= expected}[operator]


def run(args):
    import psycopg2
    from psycopg2 import sql
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    dm = config['databases']['dm']
    years_by_code = {}
    ambiguous_codes = set()
    # 对齐Core：存续且未删除；remaining_tenor_day / 365.0，空值不冒充0。
    with psycopg2.connect(dm['dsn'], connect_timeout=5) as connection:
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '10000ms'")
            cursor.execute(sql.SQL('SELECT bond_code, remaining_tenor_day FROM {}.onshore_bond_filter '
                                   'WHERE expired=0 AND deleted=0').format(sql.Identifier(dm.get('schema', 'public'))))
            for code, days in cursor:
                if not code:
                    continue
                code = code.strip()
                years = None if days is None else float(days) / 365.0
                if code in years_by_code and years_by_code[code] != years:
                    ambiguous_codes.add(code)
                years_by_code.setdefault(code, years)
    if not years_by_code:
        raise RuntimeError('DM样本为空，不能验收')
    spec = importlib.util.spec_from_file_location('remaining_years_gateway', args.gateway_script)
    gateway_module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = gateway_module
    spec.loader.exec_module(gateway_module)
    account = config['accounts'][args.account]
    gateway = gateway_module.ConsoleGateway(timeout=12, gzip_enabled=True)
    report = {'passed': False, 'checks': [], 'dmRows': len(years_by_code), 'ambiguousDmCodes': len(ambiguous_codes),
              'scope': 'GW历史查询/DM期限；未验证客户端UI和Notification推送',
              'dateRange': [args.from_date, args.to_date], 'businessWrites': 0}
    try:
        gateway.login(config['gateway']['host'], config['gateway']['port'],
                      account['username'], account['password'])
        cases = [('BASELINE', None), ('BETWEEN', ['0', '100']), ('EQ', '1'), ('LT', '1'),
                 ('LTE', '1'), ('GT', '1'), ('GTE', '1'), ('IN', ['1', '3'])]
        counts = {}
        for operator, value in cases:
            body = {'requestId': 'TENOR-CORE-' + uuid.uuid4().hex,
                    'fromDate': args.from_date, 'toDate': args.to_date,
                    'ownerScope': 'VISIBLE', 'pageNumber': 1, 'pageSize': 50}
            if operator != 'BASELINE':
                body['filter'] = {'conditions': [{'field': 'remainingYears', 'operator': operator, 'value': value}]}
            started = time.monotonic()
            reply = gateway.request(args.service, 'ficc.quote.history.search', body)
            elapsed = round((time.monotonic() - started) * 1000, 2)
            if reply.get('Code') != '0000':
                raise AssertionError('历史接口业务错误，operator=' + operator + ', code=' + str(reply.get('Code')))
            data = reply['Data']
            rows = data['rows']
            total = int(data['totalCount'])
            if len(rows) != min(50, total):
                raise AssertionError('第一页数量与totalCount不符')
            ids = [row['quote']['quoteId'] for row in rows]
            if len(ids) != len(set(ids)):
                raise AssertionError('第一页存在重复报价')
            if operator != 'BASELINE':
                for row in rows:
                    code = row['quote']['securityId']
                    if code in ambiguous_codes:
                        raise AssertionError('命中券的DM期限有歧义，需核对Core实际快照')
                    if not matches(years_by_code.get(code), operator, value):
                        raise AssertionError('历史结果与当前DM期限不符；核对Core刷新水位，operator=' + operator)
            counts[operator] = total
            report['checks'].append({'operator': operator, 'totalCount': total, 'returnedRows': len(rows),
                                     'elapsedMillis': elapsed, 'requestId': body['requestId'], 'passed': True})
            if operator == 'BETWEEN' and total > 50:
                body.update(requestId='TENOR-CORE-' + uuid.uuid4().hex, pageNumber=2)
                second = gateway.request(args.service, 'ficc.quote.history.search', body)
                if second.get('Code') != '0000' or int(second['Data']['totalCount']) != total:
                    raise AssertionError('第二页错误或测试期间历史数据变化')
                second_rows = second['Data']['rows']
                if len(second_rows) != min(50, total - 50):
                    raise AssertionError('第二页数量不符')
                if set(ids).intersection(row['quote']['quoteId'] for row in second_rows):
                    raise AssertionError('前两页存在重复报价')
                for row in second_rows:
                    code = row['quote']['securityId']
                    if code in ambiguous_codes or not matches(years_by_code.get(code), operator, value):
                        raise AssertionError('第二页存在条件外的券')
                report['checks'].append({'operator': operator, 'pageNumber': 2, 'passed': True})
            time.sleep(.3)
        if counts['BASELINE'] == 0:
            raise AssertionError('日期内没有历史报价，不能以空结果验收')
        if counts['LTE'] != counts['LT'] + counts['EQ'] or counts['GTE'] != counts['GT'] + counts['EQ']:
            raise AssertionError('开闭边界计数不一致，或测试期间数据发生变化')
        if counts['GT'] + counts['LTE'] > counts['BASELINE'] or counts['IN'] < counts['EQ']:
            raise AssertionError('期限分区/集合计数不一致')
        report['passed'] = True
        report['emptyCases'] = [key for key, value in counts.items() if value == 0]
        report['limitations'] = '空结果用例不证明存在边界样本；延迟仅串行观测，不是并发容量验收。'
    finally:
        gateway.disconnect()
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True, help='既有私有测试配置：gateway/accounts/databases.dm')
    parser.add_argument('--gateway-script', type=Path, default=Path(__file__).parent / 'cgws_ficc_tests/gateway_wire.py')
    parser.add_argument('--account', default='trader')
    parser.add_argument('--service', default='QuoteSvr')
    parser.add_argument('--from-date', required=True)
    parser.add_argument('--to-date', required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        run(args)
    else:
        subprocess.run([sys.executable, __file__, *sys.argv[1:], '--child'], timeout=180, check=True)


if __name__ == '__main__':
    main()
