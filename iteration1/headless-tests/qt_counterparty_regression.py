"""真实QT接入接口的CRM字段回归；不启动外部FIX，不写DM/CRM造数。"""
import argparse
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import uuid

from psycopg2 import sql

from cgws_ficc_tests.database import Database, decode
from cgws_ficc_tests.transport import Gateway


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--intake-auth-file', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cleanup', action='store_true')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    assert config.get('allowWrites'), '需要授权创建并清理测试报价'
    state = json.loads(args.state.read_text(encoding='utf-8')) if args.state.exists() else {'quotes': []}
    assert args.cleanup or not state['quotes'], '存在旧台账，先执行--cleanup'
    report = {'passed': False, 'checks': [], 'uiTested': False, 'externalFixTested': False}
    gateway = Gateway(config['gateway'],
                      config['accounts']['trader'], lambda event: None)
    database = Database(config['databases']['ficc'], 5000)
    fields = ('institutionId', 'institutionName', 'contactId', 'contactName')

    def save():
        args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')

    def check(ok, label):
        assert ok, label
        report['checks'].append(label)

    def get(identifier):
        return gateway.data('ficc.quote.get', {'quoteId': identifier})['quote']

    def create(names, intake=None):
        item = {'clientQuoteId': 'CRM-REG-' + uuid.uuid4().hex, 'securityId': '250220.IB',
                'side': '1', 'price': '2.5123', 'quoteType': '1', 'yieldType': '1', 'quantity': '1',
                'settlType': '2', 'tradeDate': str(datetime.now(timezone(timedelta(hours=8))).date()), **names}
        ledger = {'clientQuoteId': item['clientQuoteId']}
        state['quotes'].append(ledger)
        save()
        request = {'quotes': [item]}
        if intake is not None:
            request['intake'] = intake
        result = gateway.data('ficc.quote.create', request)['results'][0]
        assert result['Code'] == '0000', result.get('Msg')
        ledger['quoteId'] = result['quoteId']
        save()
        return get(result['quoteId'])

    def verify(quote, expected, label):
        check({key: quote.get(key) for key in fields} == expected, label + '-get')
        row = database.quote(quote['quoteId'])
        # CRM四字段是quotes固定列；payload只存扩展字段，不能将缺键误判为落库失败。
        stored = dict(zip(fields, (row['institution_id'], row['institution_name'], row['contact_id'], row['contact_name'])))
        check(stored == expected, label + '-databaseColumns')
        check(row['status'] == quote['status'] == 'PENDING_CONFIRM', label + '-pendingStatus')
        rows = gateway.data('ficc.quote.query', {'ownerScope': 'MINE', 'status': ['PENDING_CONFIRM'], 'limit': 1000,
            'filter': {'conditions': [{'field': 'securityId', 'operator': 'EQ', 'value': '250220.IB'}]}})['quotes']
        actual = next(item for item in rows if item['quoteId'] == quote['quoteId'])
        check({key: actual.get(key) for key in fields} == expected, label + '-query')

    try:
        if not args.cleanup:
            # 使用真实报价识别已登录归属人，避免配置或猜测内部用户ID。
            owner = create({})['ownerUserId']
            token = next(line.split('=', 1)[1].strip() for line in args.intake_auth_file.read_text(encoding='utf-8-sig').splitlines()
                         if line.startswith('intake.token='))
            institutions = gateway.data('ficc.base.query', {'kind': 'INSTITUTION', 'text': '华林证券', 'limit': 100})['records']
            institution = next(item for item in institutions if item.get('institutionShortName') == '华林证券')
            institution_id = institution['institutionId']
            contacts = gateway.data('ficc.base.query', {'kind': 'CONTACT', 'institutionId': institution_id, 'limit': 100})['records']
            contact = next(item for item in contacts if item.get('contactName') and
                           sum(other.get('contactName') == item['contactName'] for other in contacts) == 1)
            matched = dict(zip(fields, (institution_id, institution['institutionShortName'], contact['contactId'], contact['contactName'])))
            empty = dict.fromkeys(fields)

            def intake(names, negotiation=None):
                identifier = 'CRM-' + uuid.uuid4().hex
                return create(names, {'token': token, 'ownerUserId': owner, 'sourceUserId': 'headless-crm-regression',
                    'externalMessageId': identifier, 'externalQuoteId': identifier,
                    'sourceTime': datetime.now(timezone(timedelta(hours=8))).isoformat(),
                    'text': 'CRM回归原始文本: ' + str(names.get('institutionName')) + ' / ' + str(names.get('contactName')),
                    **({'negotiationId': negotiation} if negotiation else {})})

            quote = intake({'institutionName': '不存在机构-' + uuid.uuid4().hex, 'contactName': '原始未匹配联系人'})
            verify(quote, empty, 'unknownInstitution')
            source = database.rows(sql.SQL('SELECT payload FROM {} WHERE id=%s').format(database.table('sources')), (quote['sourceMessageId'],))
            check('原始未匹配联系人' in decode(source[0]['payload'])['text'], 'originalSourceTextRetained')
            verify(intake({'institutionName': '华林', 'contactName': contact['contactName']}), empty, 'ambiguousInstitution')
            institution_only = {**matched, 'contactId': None, 'contactName': None}
            verify(intake({'institutionName': institution['institutionName'], 'contactName': '不存在-' + uuid.uuid4().hex}),
                   institution_only, 'unknownContact')
            verify(intake({'institutionName': institution['institutionName'], 'contactName': contact['contactName']}), matched, 'bothMatched')
            verify(intake({'institutionId': institution_id, 'institutionName': '原文名称', 'contactId': contact['contactId'],
                           'contactName': '原文联系人'}), matched, 'explicitIdsPreservedAndValidated')
            verify(intake({'institutionId': institution_id, 'institutionName': institution['institutionName'],
                           'contactName': '不存在-' + uuid.uuid4().hex}), institution_only, 'selectedInstitutionContactMiss')
            negotiation = uuid.uuid4().hex
            first = intake({'institutionName': institution['institutionName'], 'contactName': contact['contactName']}, negotiation)
            updated = intake({'institutionName': '不存在-' + uuid.uuid4().hex, 'contactName': '原始联系人'}, negotiation)
            check(first['quoteId'] == updated['quoteId'], 'pendingNegotiationUpdatesExistingQuote')
            verify(updated, empty, 'pendingUpdateClearsPreviousMatch')
            report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        cleanup_errors = []
        identifiers = set()
        for item in state['quotes']:
            try:
                identifier = item.get('quoteId')
                if not identifier:
                    rows = database.by_client_id(item['clientQuoteId'])
                    identifier = rows[0]['id'] if rows else None
                if identifier is None:
                    continue
                identifiers.add(identifier)
                quote = get(identifier)
                if quote['status'] != 'DELETED':
                    result = gateway.data('ficc.quote.delete', {'quotes': [{'quoteId': identifier, 'expectedRevision': quote['revision']}]})['results'][0]
                    assert result['Code'] == '0000', result.get('Msg')
                assert database.quote(identifier)['status'] == 'DELETED'
                item['cleaned'] = True
            except Exception as error:
                cleanup_errors.append(str(error))
        save()
        report.update(createdQuotes=len(identifiers), cleanupErrors=cleanup_errors,
                      cleanupVerifiedByDatabase=not cleanup_errors)
        report['passed'] = report['passed'] and not cleanup_errors
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        gateway.close()
        database.close()
        print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']), 'createdQuotes': len(identifiers),
                          'cleanupVerified': not cleanup_errors}))


if __name__ == '__main__':
    main()
