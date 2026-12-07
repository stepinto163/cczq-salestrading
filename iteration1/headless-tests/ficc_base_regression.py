"""真实DM→FiccBaseSvr→QuoteSvr查询回归；源库只读，不手工补入任何业务字段。"""
import argparse
import json
from decimal import Decimal
from pathlib import Path
from psycopg2 import sql

from cgws_ficc_tests.database import Database
from cgws_ficc_tests.transport import Gateway


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    report = {'passed': False, 'realGateway': True, 'uiTested': False, 'checks': [], 'requests': []}
    gateway = None
    dm = None

    def check(value, label):
        if not value:
            raise AssertionError(label)
        report['checks'].append(label)

    def evidence(event):
        if event['kind'] == 'requestReply':
            report['requests'].append({'topic': event['topic'], 'code': event['reply'].get('Code'),
                                       'message': event['reply'].get('Msg'),
                                       'elapsedMs': event['elapsedMs']})

    try:
        dm = Database(config['databases']['dm'], 10000)
        gateway = Gateway(config['gateway'],
                          config['accounts']['trader'], evidence)
        codes = config.get('ficcBaseSampleSecurityIds', ['2228017.IB', '250220.IB', '260002.IB', '2280089.IB', '112690653.IB'])
        check(bool(codes) and len(codes) == len(set(codes)), '样本券码非空且不重复')
        expected = dm.rows(sql.SQL('SELECT bond_code,maturity_date,maturity_date_calendar,embedded_option,perpetual_status,'
                           'remaining_tenor,remaining_tenor_day,latest_coupon_rate,com_uni_code '
                           'FROM {} WHERE deleted=0 AND expired=0 AND bond_code=ANY(%s)').format(dm.table('onshore_bond_filter')), (codes,))
        check(len(expected) == len(codes) and {row['bond_code'] for row in expected} == set(codes), 'DM样本均存在且券码唯一')
        first = gateway.request('ficc.reference.sync', {'PageNum': 1, 'PageSize': 1000}, 'FiccBaseSvr')
        check(first.get('Code') == '0000', '新服务真实接口响应成功')
        version = first['ReferenceVersion']
        total = first['Total']
        universe = set()
        samples = {}
        reply = first
        page = 1
        while True:
            check(reply['ReferenceVersion'] == version, '分页版本一致 ' + str(page))
            for row in reply['Datas']:
                code = row['Bond_ID']
                if code in universe:
                    raise AssertionError('分页出现重复券码 ' + code)
                universe.add(code)
                if code in codes:
                    samples[code] = row['FiccReference']
            if len(universe) == total:
                break
            check(bool(reply['Datas']) and len(universe) < total, '分页完整 ' + str(page))
            page += 1
            reply = gateway.request('ficc.reference.sync', {'PageNum': page, 'PageSize': 1000,
                                    'SnapshotVersion': version}, 'FiccBaseSvr')
            check(reply.get('Code') == '0000', '分页请求成功 ' + str(page))
        expected_codes = {row['bond_code'].strip() for row in dm.rows(
            sql.SQL("SELECT DISTINCT bond_code FROM {} WHERE deleted=0 AND expired=0 AND nullif(trim(bond_code),'') IS NOT NULL").format(dm.table('onshore_bond_filter')))}
        check(universe == expected_codes, '全量券码集合与DM有效范围一致')
        incremental = gateway.request('ficc.reference.sync', {'PageNum': 1, 'PageSize': 1000,
                                      'ReferenceVersion': version, 'SnapshotVersion': version}, 'FiccBaseSvr')
        check(incremental.get('Code') == '0000' and incremental['Total'] == 0, '无变化检查点返回空增量')
        invalid = gateway.request('ficc.reference.sync', {'PageNum': 0, 'PageSize': 1000}, 'FiccBaseSvr')
        check(invalid.get('Code') == '1001', '非法页码明确拒绝')
        output = gateway.data('ficc.base.get', {'kind': 'SECURITY', 'ids': codes})['records']
        quote_rows = {row['securityId']: row for row in output}
        check(set(quote_rows) == set(codes), 'QuoteSvr返回全部样本')
        for row in expected:
            code = row['bond_code']
            for scope, actual in [('FiccBaseSvr', samples[code]), ('QuoteSvr', quote_rows[code])]:
                prefix = scope + ' ' + code + ' '
                check(actual.get('dataVendor') == 'DM', prefix + '资料来源')
                check(actual.get('maturityDate') == (str(row['maturity_date']) if row['maturity_date'] is not None else None), prefix + '最终到期日')
                option = str(row['maturity_date_calendar']) if row['maturity_date_calendar'] is not None and (
                    row['embedded_option'] in (0, 2) or row['perpetual_status'] == 1) else None
                check(actual.get('optionDate') == option, prefix + '行权日及非含权空值')
                check(actual.get('showTenor') == row['remaining_tenor'], prefix + 'DM两段期限')
                if row['remaining_tenor_day'] is None:
                    check(actual.get('remainingYears') is None, prefix + '期限缺失不补造')
                else:
                    check(actual.get('remainingYears') is not None and abs(Decimal(str(actual['remainingYears'])) - Decimal(row['remaining_tenor_day']) / 365) < Decimal('0.000000001'), prefix + 'Core日数口径')
                if row['latest_coupon_rate'] is None:
                    check(actual.get('couponRate') is None, prefix + '票息缺失不补零')
                else:
                    check(actual.get('couponRate') is not None and Decimal(str(actual['couponRate'])) == row['latest_coupon_rate'], prefix + '票息')
                check(actual.get('issuerId') == (str(row['com_uni_code']) if row['com_uni_code'] is not None else None), prefix + 'DM发行人编码')
        preference = gateway.data('ficc.notification.preference.get', {})
        check('preference' in preference, 'NotificationSvr真实登录与业务查询成功')
        report.update(passed=True, universeCount=total, pages=page,
                      samples={code: {key: value for key, value in row.items() if key in
                               ['securityId','optionDate','maturityDate','showTenor','remainingYears','dataVendor','issuerName']}
                               for code, row in quote_rows.items()})
    finally:
        if gateway:
            gateway.close()
        if dm:
            dm.connection.close()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']), 'universeCount': report.get('universeCount')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
