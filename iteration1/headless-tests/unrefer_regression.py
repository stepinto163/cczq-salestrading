"""一次还原真实网关回归；分两阶段用于外部标准脚本重启服务，无UI操作。"""
import argparse
import json
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from psycopg2 import sql
from cgws_ficc_tests.database import Database
from cgws_ficc_tests.transport import Gateway


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True, help='本机恢复/清理台账，不作为公开测试证据')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--phase', choices=['before-restart', 'after-restart', 'cleanup'], required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    if not config.get('allowWrites'):
        raise RuntimeError('该功能回归需要配置allowWrites=true')
    state = json.loads(args.state.read_text(encoding='utf-8')) if args.state.exists() else {'ids': [], 'checks': []}
    if args.phase == 'before-restart' and state['ids']:
        raise RuntimeError('存在未清理台账，禁止重复创建')
    db = Database(config['databases']['ficc'], 5000)
    gateway = Gateway(config['gateway'], config['accounts']['trader'], lambda value: None)

    def save():
        args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')

    def check(condition, name):
        if not condition:
            raise AssertionError(name)
        state['checks'].append(name)
        save()

    def get(identifier):
        return gateway.data('ficc.quote.get', {'quoteId': identifier})['quote']

    def write(operation, identifier=None, body=None, request=None):
        request = request or {'requestId': 'UNREFER-TEST-' + uuid.uuid4().hex,
                              'quotes': [body or {'quoteId': identifier, 'expectedRevision': get(identifier)['revision']}]}
        result = gateway.data('ficc.quote.' + operation, request)['results'][0]
        if result.get('Code') == '0000' and operation in ('create', 'unrefer'):
            if result['quoteId'] not in state['ids']:
                state['ids'].append(result['quoteId'])
                save()
        return result

    def success(operation, identifier=None, body=None):
        result = write(operation, identifier, body)
        if result['Code'] != '0000':
            raise AssertionError(operation + ': ' + result.get('Msg', '操作失败'))
        return result['quoteId']

    def cleanup():
        for identifier in state['ids']:
            quote = get(identifier)
            if quote['status'] == 'ACTIVE':
                success('refer', identifier)
                quote = get(identifier)
            if quote['status'] != 'DELETED':
                success('delete', identifier)
        state['cleanupDeleted'] = len(state['ids'])
        save()

    try:
        if args.phase == 'before-restart':
            contacts = gateway.data('ficc.base.query', {'kind': 'CONTACT', 'limit': 100})['records']
            contact = next(row for row in contacts if row.get('contactId') and (row.get('institutionId') or row.get('institutionIds')))
            institution = contact.get('institutionId') or contact['institutionIds'][0]
            # 仅使用真实资料中存在且当前无相同业务键有效价的券，避免替换用户原有报价。
            security = None
            candidates = config.get('sampleSecurityIds') or [row['securityId'] for row in gateway.data(
                'ficc.base.query', {'kind': 'SECURITY', 'limit': 50})['records']]
            for candidate in candidates:
                active = db.rows(sql.SQL("SELECT count(*) AS n FROM {} WHERE security_id=%s AND status='ACTIVE'"
                                     " AND side='1' AND settl_type='2' AND institution_id=%s AND contact_id=%s").format(db.table('quotes')),
                                 (candidate, institution, contact['contactId']))
                if active[0]['n'] == 0:
                    ref = gateway.request('ficc.base.get', {'kind': 'SECURITY', 'ids': [candidate]})
                    if ref.get('Code') == '0000' and ref.get('Data', {}).get('records'):
                        security = candidate
                        break
            if security is None:
                raise RuntimeError('没有不影响既有有效报价的真实债券样本')
            fields = {'securityId': security, 'institutionId': institution, 'contactId': contact['contactId'],
                      'side': '1', 'settlType': '2', 'quoteType': '1', 'yieldType': '1', 'price': '2.1', 'quantity': '1',
                      'tradeDate': str(datetime.now(timezone(timedelta(hours=8))).date())}

            def active():
                identifier = success('create', body={**fields, 'clientQuoteId': 'UNREFER-TEST-' + uuid.uuid4().hex})
                success('confirm', identifier)
                return identifier

            original = active()
            success('refer', original)
            current = active()
            stream = gateway.data('ficc.quote.stream.open', {})
            gateway.subscribe(stream['pushTopic'])
            view = 'UNREFER-' + uuid.uuid4().hex
            gateway.data('ficc.quote.view.open', {'viewId': view, 'ownerScope': 'MINE', 'status': ['ACTIVE'], 'pageSize': 100,
                         'filter': {'conditions': [{'field': 'securityId', 'operator': 'EQ', 'value': security}]}})
            gateway.drain()
            request = {'requestId': 'UNREFER-TEST-' + uuid.uuid4().hex,
                       'quotes': [{'quoteId': original, 'expectedRevision': get(original)['revision']}]}
            result = write('unrefer', request=request)
            check(result['Code'] == '0000', '首次还原成功')
            restored = result['quoteId']
            state.update({'original': original, 'restored': restored, 'request': request, 'result': result})
            save()
            check(get(original)['status'] == 'REFERRED', '原报价保持REFERRED')
            check(get(current)['status'] == 'REFERRED', '同六字段旧有效报价自动Refer')
            check(get(restored)['status'] == 'ACTIVE', '还原生成新有效报价')
            deadline = time.monotonic() + 12
            removals, additions = set(), set()

            def changes(value):
                if isinstance(value, dict):
                    if value.get('viewId') == view:
                        removals.update(value.get('removeIds', []))
                        additions.update(value.get('upsertIds', []))
                    for nested in value.values():
                        changes(nested)
                elif isinstance(value, list):
                    for nested in value:
                        changes(nested)

            while time.monotonic() < deadline:
                changes(gateway.drain())
                if current in removals and restored in additions:
                    break
                time.sleep(0.2)
            check(current in removals and restored in additions, '真实订阅收到旧价移除和新价加入')
            check(write('unrefer', original)['Code'] == '1005', '新请求重复还原被拒绝')
            check(get(restored)['status'] == 'ACTIVE', '拒绝操作不撤销现有有效价')
            success('refer', restored)
            check(write('unrefer', request=request) == result, '成功请求重放返回原结果')
            check(get(restored)['status'] == 'REFERRED', '重放不激活已撤销的新报价')
            third = success('unrefer', restored)
            check(get(third)['clonedFromQuoteId'] == restored, '新报价自身可还原一次形成A到B到C')
            records = db.rows(sql.SQL('SELECT original_quote_id FROM {} WHERE original_quote_id IN (%s,%s)').format(db.table('quote_unrefer_records')), (original, restored))
            check(len(records) == 2, '两次还原关系已持久化')
            check(db.quote(current)['status'] == 'REFERRED' and db.quote(third)['status'] == 'ACTIVE', '真实数据库状态与接口一致')
            state['beforeRestartPassed'] = True
            save()
        elif args.phase == 'after-restart':
            if not state.get('beforeRestartPassed'):
                raise RuntimeError('重启前阶段尚未通过')
            check(write('unrefer', state['original'])['Code'] == '1005', '重启后重复还原仍被拒绝')
            check(write('unrefer', request=state['request']) == state['result'], '重启后原请求仍幂等')
            check(get(state['restored'])['status'] == 'REFERRED', '重启后重放未改变报价状态')
            cleanup()
        else:
            cleanup()
    except Exception:
        cleanup()
        raise
    finally:
        gateway.close()
        db.close()
        args.report.write_text(json.dumps({'realGateway': True, 'checks': state['checks'],
                  'created': len(state['ids']), 'cleanupDeleted': state.get('cleanupDeleted', 0),
                  'beforeRestartPassed': state.get('beforeRestartPassed', False), 'uiTested': False,
                  'uiExcludedByUser': True}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'checks': len(state['checks']), 'phase': args.phase, 'cleanupDeleted': state.get('cleanupDeleted', 0)}))


if __name__ == '__main__':
    run()
