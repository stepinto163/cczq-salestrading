"""真实GW→Quote→Parser价格标签回归，以及真实服务DPS文件分流核对；不操作桌面。"""
import argparse
import json
import time
import uuid
from collections import Counter
from decimal import Decimal
from pathlib import Path

from cgws_ficc_tests.transport import Gateway


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--log-dir', type=Path, required=True)
    parser.add_argument('--date', required=True, help='运行服务日志日期，例如20261126')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True, help='本机测试报价清理台账，不上传')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    if not config.get('allowWrites'):
        raise RuntimeError('推送验证需要创建并删除一条待确认报价，请配置allowWrites')
    if args.state.exists() and not json.loads(args.state.read_text(encoding='utf-8')).get('deleted'):
        raise RuntimeError('有未清理台账，先检查上次创建结果，禁止重复运行')
    paths = {name: args.log_dir / (name + '_' + args.date + '.log') for name in (
        'QuoteSvr', 'QuoteSvr-dps', 'NotificationSvr', 'NotificationSvr-dps')}
    offsets = {name: path.stat().st_size for name, path in paths.items()}
    report = {'realGateway': True, 'uiTested': False, 'cases': [], 'logs': {}, 'pendingQuoteDeleted': False}
    state = {}
    gateway = Gateway(config['gateway'],
                      config['accounts']['trader'], lambda value: None)

    def request(topic, body, server=None):
        return gateway.request(topic, {**body, 'requestId': 'V186-' + uuid.uuid4().hex}, server)

    def data(topic, body, server=None):
        reply = request(topic, body, server)
        assert reply['Code'] == '0000', (topic, reply.get('Code'), reply.get('Msg'))
        return reply['Data']

    def cleanup():
        if state.get('quoteId') and not state.get('deleted'):
            quote = data('ficc.quote.get', {'quoteId': state['quoteId']})['quote']
            if quote['status'] != 'DELETED':
                result = data('ficc.quote.delete', {'quotes': [
                    {'quoteId': state['quoteId'], 'expectedRevision': quote['revision']} ]})['results'][0]
                assert result['Code'] == '0000', result.get('Msg')
            assert data('ficc.quote.get', {'quoteId': state['quoteId']})['quote']['status'] == 'DELETED'
            state['deleted'] = True
            args.state.write_text(json.dumps(state), encoding='utf-8')
            report['pendingQuoteDeleted'] = True

    try:
        cases = []
        for prices, tag, price_type in [(['3.00', '3.12', '3.11', '3.12'], '', 0),
                                       (['2.11', '2.12', '2.11', '2.12'], '（到期）', 0),
                                       (['110.12', '111.12', '110.12', '111.12'], '(净)', 1),
                                       (['120.12', '121.12', '120.12', '121.12'], '(全)', 2)]:
            for index, price in enumerate(prices):
                direction = 'bid' if index < 2 else 'ofr'
                days = index % 2
                cases.append((f'{direction} 2280382 22东台城投债 {price}{tag} 3kw +{days}', price, price_type, days, direction))
        for content, price, price_type, days, direction in cases:
            raw = request('stc.parser.bond', {'content': content, 'raw': True,
                          'userName': config['accounts']['trader']['username']}, 'ParserSvr')
            assert raw['Code'] == '0000', 'Parser真实接口失败: ' + str(raw.get('Code')) + ' ' + str(raw.get('Msg'))
            assert len(raw['Datas']['lstQuote']) == 1, '解析条数不符: ' + content
            parsed = raw['Datas']['lstQuote'][0]
            assert Decimal(parsed['Price']) == Decimal(price), content
            assert parsed['priceType'] == price_type and parsed['Volume'] == '3000', content
            assert parsed['settlementDay'] == '+' + str(days) and parsed['Direction'] == direction, content
            rows = data('ficc.quote.accurate.identify', {'content': content})['Datas']
            assert len(rows) == 1, content
            row = rows[0]
            # 既有协议：Parser的0收益率转换为前端priceType=3，净价1、全价2保持不变。
            expected_quote_type = 3 if price_type == 0 else price_type
            assert Decimal(str(row['price'])) == Decimal(price) and int(row['priceType']) == expected_quote_type, content
            assert Decimal(str(row['qty'])) == Decimal(3000) and row['settlType'] == str(days + 1), content
            assert row['side'] == ('1' if direction == 'bid' else '2'), content
            report['cases'].append({'input': content, 'price': price, 'priceType': price_type,
                                    'parserPassed': True, 'quotePassed': True})
        data('ficc.notification.preference.get', {})
        data('ficc.notification.query', {'limit': 10})
        invalid = request('ficc.quote.get', {})
        assert invalid['Code'] != '0000'
        stream = data('ficc.quote.stream.open', {})
        gateway.subscribe(stream['pushTopic'])
        data('ficc.quote.view.open', {'viewId': 'V186-' + uuid.uuid4().hex,
             'ownerScope': 'MINE', 'status': ['PENDING_CONFIRM'], 'pageSize': 100})
        gateway.drain()
        client_quote_id = 'V186-' + uuid.uuid4().hex
        state.update({'clientQuoteId': client_quote_id, 'deleted': False})
        args.state.write_text(json.dumps(state), encoding='utf-8')
        result = data('ficc.quote.create', {'quotes': [{'clientQuoteId': client_quote_id,
            'securityId': '2280382.IB', 'side': '1', 'quoteType': '1', 'yieldType': '1',
            'price': '2.11', 'quantity': '1', 'settlType': '1'}]})['results'][0]
        assert result['Code'] == '0000', result.get('Msg')
        state['quoteId'] = result['quoteId']
        args.state.write_text(json.dumps(state), encoding='utf-8')
        deadline = time.monotonic() + 8
        received = []
        while time.monotonic() < deadline and not received:
            received = gateway.drain()
            if not received:
                time.sleep(0.2)
        assert received, '真实订阅未收到报价变更'
        report['realPushReceived'] = True
        cleanup()
        time.sleep(0.5)
        logs = {}
        for name, path in paths.items():
            with path.open('rb') as stream_file:
                stream_file.seek(offsets[name])
                logs[name] = stream_file.read().decode('utf-8', errors='replace').splitlines()
        for service in ('QuoteSvr', 'NotificationSvr'):
            bodies = [line.split(' - ', 1)[1] for line in logs[service + '-dps'] if ' - DPS ' in line]
            assert bodies and all(' body=' in line for line in bodies), service + ' DPS仍混有摘要'
            summaries = [line.split(' - ', 1)[1] for line in logs[service]
                         if ' - DPS ' in line and 'sourceLogger=' in line]
            assert all(' body=' not in line for line in summaries), service + ' 应用日志混入正文'
            body_counts = Counter(line.split(' bodyTruncated=', 1)[0] for line in bodies
                                  if 'originRequestId="V186-' in line)
            summary_counts = Counter(line for line in summaries if 'originRequestId="V186-' in line)
            assert body_counts and body_counts == summary_counts, service + ' 摘要/正文事件不一致'
            # 一个请求可触发多次推送/下游调用，共享上下文不等于同一事件。
            # 入站请求和应答则按唯一requestId、方向和来源分别核对，不能重复。
            inbound = {key: count for key, count in body_counts.items()
                       if key.startswith(('DPS REQUEST ', 'DPS REPLY '))
                       and ('sourceLogger=ficc.quote.dps' in key or 'sourceLogger=ficc.notification.dps' in key)}
            assert inbound and all(count == 1 for count in inbound.values()), service + ' 入站事件重复写入'
            report['logs'][service] = {'matchedEvents': sum(body_counts.values()), 'oneBodyPerInboundEvent': True,
                                      'dpsBodyLines': len(bodies), 'directions': sorted(set(line.split()[1] for line in bodies))}
        assert any('WARN' in line and 'REQUEST state=COMPLETED' in line for line in logs['QuoteSvr'])
        report['businessWarningRetained'] = True
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        try:
            cleanup()
        finally:
            gateway.close()
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'cases': len(report['cases']), 'logs': report['logs'], 'passed': report.get('passed')}, ensure_ascii=False))


if __name__ == '__main__':
    run()
