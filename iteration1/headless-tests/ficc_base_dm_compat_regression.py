"""增量回归：真实DM字段下发、历史期限冻结；最多创建一条报价并通过接口清理。"""
import argparse
import json
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

from psycopg2 import sql
from cgws_ficc_tests.database import Database, json_default
from cgws_ficc_tests.transport import Gateway


FREQUENCY = {1: 'Y1', 2: 'M6', 4: 'M3', 12: 'M1'}
COUPON = {1: 'FIXED', 2: 'FLOATING', 3: 'FLOATING', 4: 'FLOATING', 5: 'FLOATING'}
RATE = {1: 'Regular', 2: 'Depo', 3: 'LPR', 4: 'Shibor', 5: 'OTHER'}
OWNERSHIP = {1: 'YQ', 2: 'GQ', 3: 'MQ', 4: 'Other', 5: 'Other'}
TERM_FIELDS = ('dataVendor', 'remainingYears', 'showTenor', 'optionDate', 'maturityDate')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists():
        raise RuntimeError('报告已存在，请换新路径；禁止覆盖未清理测试的标识')
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    report = {'passed': False, 'uiTested': False, 'checks': [], 'quoteId': None,
              'clientQuoteId': 'DM-COMPAT-' + uuid.uuid4().hex, 'cleanupDeleted': False}
    gateway = dm = db = None

    def save():
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=json_default), encoding='utf-8')

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        report['checks'].append(label)

    def get_quote():
        return gateway.data('ficc.quote.get', {'quoteId': report['quoteId']})['quote']

    def write(operation, quote):
        response = gateway.data('ficc.quote.' + operation, {'quotes': [quote]})['results'][0]
        check(response.get('Code') == '0000', operation + '成功')
        return response

    try:
        save()
        dm = Database(config['databases']['dm'], 10000)
        db = Database(config['databases']['ficc'], 10000)
        gateway = Gateway(config['gateway'],
                          config['accounts']['trader'], lambda event: None)
        codes = config.get('ficcBaseSampleSecurityIds', ['2228017.IB', '250220.IB', '260002.IB', '2280089.IB', '112690653.IB'])
        source = dm.rows(sql.SQL('SELECT bond_code, embedded_option, interest_payment_frequency,'
                                 'coupon_rate_v3_filter_type,business_filter_nature,pledge_status FROM {} '
                                 'WHERE deleted=0 AND expired=0 AND bond_code=ANY(%s)').format(dm.table('onshore_bond_filter')), (codes,))
        check(len(source) == len(codes) and len({row['bond_code'] for row in source}) == len(codes), 'DM样本存在且唯一')
        direct = {}
        first = gateway.request('ficc.reference.sync', {'PageNum': 1, 'PageSize': 2000}, 'FiccBaseSvr')
        check(first.get('Code') == '0000', 'FiccBaseSvr全量同步成功')
        version = first['SnapshotVersion']
        for page in range(1, (first['Total'] + 1999) // 2000 + 1):
            reply = first if page == 1 else gateway.request('ficc.reference.sync',
                    {'PageNum': page, 'PageSize': 2000, 'SnapshotVersion': version}, 'FiccBaseSvr')
            check(reply.get('Code') == '0000' and reply['SnapshotVersion'] == version, '分页版本一致' + str(page))
            for row in reply['Datas']:
                if row['Bond_ID'] in codes:
                    direct[row['Bond_ID']] = row['FiccReference']
        records = gateway.data('ficc.base.get', {'kind': 'SECURITY', 'ids': codes})['records']
        downstream = {row['securityId']: row for row in records}
        check(set(direct) == set(codes) == set(downstream), '新服务和QuoteSvr均返回全部样本')
        report['samples'] = []
        for row in source:
            code = row['bond_code']
            expected = {'couponFrequency': FREQUENCY.get(row['interest_payment_frequency']),
                        'couponType': COUPON.get(row['coupon_rate_v3_filter_type']),
                        'rateIndex': RATE.get(row['coupon_rate_v3_filter_type']),
                        'ownershipType': OWNERSHIP.get(row['business_filter_nature']),
                        'isMortgage': row['pledge_status'] == 1}
            for stage, actual in [('Base', direct[code]), ('Quote', downstream[code])]:
                for field, value in expected.items():
                    check(actual.get(field) == value, stage + ' ' + code + ' ' + field)
            report['samples'].append({'securityId': code, 'expected': expected,
                                      'actual': {field: downstream[code].get(field) for field in expected}})
        check(any(row['coupon_rate_v3_filter_type'] in COUPON for row in source), '不是全空样本验证')
        check(config.get('allowWrites') is True, '配置明确允许一条测试报价写入')
        chosen = None
        for row in source:
            if row['embedded_option'] != 0:
                continue
            active = db.rows(sql.SQL("SELECT count(*) AS n FROM {} WHERE security_id=%s AND status='ACTIVE'")
                             .format(db.table('quotes')), (row['bond_code'],))[0]['n']
            if active == 0:
                chosen = row['bond_code']
                break
        check(chosen is not None, '找到含权且无既有有效报价的样本，避免触发替换')
        contacts = gateway.data('ficc.base.query', {'kind': 'CONTACT', 'limit': 100})['records']
        contact = next((row for row in contacts if row.get('contactId') and
                        (row.get('institutionId') or row.get('institutionIds'))), None)
        check(contact is not None, '使用实际CRM联系人和机构')
        institution = contact.get('institutionId') or contact['institutionIds'][0]
        before = gateway.data('ficc.base.get', {'kind': 'SECURITY', 'ids': [chosen]})['records'][0]
        today = str(datetime.now(timezone(timedelta(hours=8))).date())
        item = {'securityId': chosen, 'side': '1', 'settlType': '2', 'quoteType': '1', 'yieldType': '1',
                'price': '2.5', 'quantity': '1', 'tradeDate': today, 'institutionId': institution,
                'contactId': contact['contactId'], 'clientQuoteId': report['clientQuoteId']}
        save()
        result = gateway.data('ficc.quote.create', {'confirmOnCreate': True, 'quotes': [item]})['results'][0]
        if result.get('quoteId'):
            report['quoteId'] = result['quoteId']
            save()
        check(result.get('Code') == '0000' and report['quoteId'], '真实创建并确认报价')
        after = gateway.data('ficc.base.get', {'kind': 'SECURITY', 'ids': [chosen]})['records'][0]
        check(all(before.get(field) == after.get(field) for field in TERM_FIELDS), '捕获窗口内DM资料未变')
        stored = db.rows(sql.SQL('SELECT snapshot FROM {} WHERE quote_id=%s').format(db.table('quote_history_daily')),
                         (report['quoteId'],))
        check(len(stored) == 1, '历史表一条最终记录')
        frozen = stored[0]['snapshot']['quote']['_historyDisplay']['reference'] if 'quote' in stored[0]['snapshot'] else stored[0]['snapshot']['_historyDisplay']['reference']
        history = gateway.data('ficc.quote.history.search', {'fromDate': today, 'toDate': today,
                    'ownerScope': 'MINE', 'pageNumber': 1, 'pageSize': 100,
                    'filter': {'conditions': [{'field': 'securityId', 'operator': 'EQ', 'value': chosen}]}})
        matching = [row for row in history['rows'] if row['quote']['quoteId'] == report['quoteId']]
        check(len(matching) == 1, '历史接口返回本次报价')
        for field in TERM_FIELDS:
            check(frozen.get(field) == before.get(field), '历史表原样冻结 ' + field)
            check(matching[0]['reference'].get(field) == before.get(field), '历史接口原样返回 ' + field)
        report['history'] = {'securityId': chosen, 'expected': {field: before.get(field) for field in TERM_FIELDS},
                             'stored': {field: frozen.get(field) for field in TERM_FIELDS}}
        quote = get_quote()
        write('refer', {'quoteId': report['quoteId'], 'expectedRevision': quote['revision']})
        referred = db.rows(sql.SQL('SELECT snapshot FROM {} WHERE quote_id=%s').format(db.table('quote_history_daily')),
                           (report['quoteId'],))[0]['snapshot']
        referred = referred.get('quote', referred)['_historyDisplay']['reference']
        check(all(referred.get(field) == frozen.get(field) for field in TERM_FIELDS), '撤销保留已冻结DM期限')
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        try:
            # 只按本次唯一幂等键找回可能已落库但响应超时的报价，不扩大清理范围。
            if gateway and db:
                if not report['quoteId']:
                    found = db.rows(sql.SQL('SELECT id FROM {} WHERE client_id=%s').format(db.table('quotes')),
                                    (report['clientQuoteId'],))
                    if len(found) == 1:
                        report['quoteId'] = found[0]['id']
                if report['quoteId']:
                    quote = get_quote()
                    if quote['status'] == 'ACTIVE':
                        write('refer', {'quoteId': report['quoteId'], 'expectedRevision': quote['revision']})
                        quote = get_quote()
                    if quote['status'] != 'DELETED':
                        write('delete', {'quoteId': report['quoteId'], 'expectedRevision': quote['revision']})
                    report['cleanupDeleted'] = get_quote()['status'] == 'DELETED'
                    check(report['cleanupDeleted'], '本次报价已通过接口删除，审计记录保留')
        except Exception as error:
            report['passed'] = False
            report['cleanupError'] = str(error)
        finally:
            save()
            if gateway:
                gateway.close()
            if dm:
                dm.connection.close()
            if db:
                db.connection.close()
    if not report['passed']:
        raise SystemExit(1)
    print(json.dumps({'passed': True, 'checks': len(report['checks']), 'cleanupDeleted': report['cleanupDeleted']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
