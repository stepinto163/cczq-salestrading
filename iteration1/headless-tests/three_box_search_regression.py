"""三个独立搜索框的真实网关回归；使用真实基础资料/CRM，测试报价通过API清理。"""
import argparse
import json
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from psycopg2 import sql
from cgws_ficc_tests.database import Database
from cgws_ficc_tests.transport import Gateway
from cgws_ficc_tests.oracle import values
from cgws_ficc_tests.search_regression_cases import expected_ids, mixed_cases


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--securities', nargs=2, default=['2280382.IB', '250220.IB'])
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    assert config['allowWrites'], '需要授权本机测试报价写入'
    assert not args.state.exists(), '清理旧台账后再运行'
    state = {'quotes': [], 'views': []}
    report = {'passed': False, 'realGateway': True, 'uiTested': False, 'checks': [], 'requests': [], 'coverageGaps': []}
    def evidence(event):
        if event['kind'] == 'requestReply' and event['topic'] in ('ficc.quote.query','ficc.quote.view.open','ficc.quote.history.search'):
            report['requests'].append({'topic':event['topic'], 'requestId':event['request']['requestId'],
                'filter':event['request'].get('filter'), 'elapsedMs':event['elapsedMs'], 'code':event['reply'].get('Code')})
    clients = {role: Gateway(config['gateway'],config['accounts'][role],evidence)
               for role in ('trader','observer')}
    gateway = clients['trader']
    db = Database(config['databases']['ficc'], 5000)
    dm = None
    primary, secondary = args.securities
    today = str(datetime.now(timezone(timedelta(hours=8))).date())
    def save():
        args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    def check(ok, label):
        assert ok, label
        report['checks'].append(label)
    def condition(field, value, operator='CONTAINS'):
        return {'field':field,'operator':operator,'value':value}
    def get(role, identifier):
        return clients[role].data('ficc.quote.get', {'quoteId':identifier})['quote']
    def write(role, operation, body):
        reply = clients[role].data('ficc.quote.'+operation, {'quotes':[body]})['results'][0]
        assert reply['Code']=='0000', operation+': '+reply.get('Msg','')
        return reply
    try:
        refs = {code:gateway.data('ficc.base.get',{'kind':'SECURITY','ids':[code]})['records'][0]
                for code in args.securities}
        dm = Database(config['databases']['dm'], 5000)
        attributes = {}
        for code in args.securities:
            rows = dm.rows(sql.SQL('SELECT * FROM {} WHERE bond_code=%s AND deleted=0 AND expired=0 LIMIT 2').format(dm.table('onshore_bond_filter')), (code,))
            assert len(rows) == 1, 'DM样本不存在或不唯一: ' + code
            row = rows[0]
            row['_businessDate'] = today
            attributes[code] = values(row)
            attributes[code].update(dm.regions(row))
        contacts = gateway.data('ficc.base.query',{'kind':'CONTACT','limit':100})['records']
        chosen = {}
        for contact in contacts:
            institution = contact.get('institutionId') or next(iter(contact.get('institutionIds',[])),None)
            if not institution or institution in chosen:
                continue
            rows = db.rows(sql.SQL("SELECT id FROM {} WHERE contact_id=%s AND security_id IN (%s,%s) AND status IN ('ACTIVE','PENDING_CONFIRM') LIMIT 1").format(db.table('quotes')),
                           (contact['contactId'],primary,secondary))
            if rows:
                continue
            chosen[institution] = contact
            if len(chosen)==2:
                break
        assert len(chosen)==2, '真实CRM与未占用对手不足'
        selections = list(chosen.items())
        for role, code, index in [('trader',primary,0),('observer',primary,0),('trader',primary,1),('trader',secondary,0)]:
            institution, contact = selections[index]
            body = {'securityId':code,'side':'1','quoteType':'1','yieldType':'1','price':'2.5123','quantity':'123',
                    'settlType':'2','tradeDate':today,'institutionId':institution,'contactId':contact['contactId'],
                    'clientQuoteId':'THREE-BOX-'+uuid.uuid4().hex}
            item = {'role':role,'clientQuoteId':body['clientQuoteId']}
            state['quotes'].append(item)
            save()
            created = write(role,'create',body)
            item['quoteId']=created['quoteId']
            save()
            current=get(role,item['quoteId'])
            write(role,'confirm',{'quoteId':item['quoteId'],'expectedRevision':current['revision']})
            item['quote']=get(role,item['quoteId'])
            save()
        fixtures={item['quoteId']:item['quote'] for item in state['quotes']}
        owner_names={item['quote']['ownerUserId']:config['accounts'][item['role']]['username'] for item in state['quotes']}
        institution_name=state['quotes'][0]['quote']['institutionName']
        check(bool(institution_name), '真实CRM提供报价机构名称')
        check(len(set(q['institutionName'] for q in fixtures.values()))==2,'真实两家报价机构')
        # 对真实报价发送必定失败的更新；错误信息供用户阅读，诊断仍留在结构化error。
        sample = state['quotes'][0]['quote']
        failures = [
            ('revisionConflict', 'update', {'quoteId': sample['quoteId'], 'expectedRevision': '0', 'price': '2.7'}, '1004'),
            ('invalidPrice', 'update', {'quoteId': sample['quoteId'], 'expectedRevision': sample['revision'], 'price': 'INVALID-PRICE'}, '1001'),
            ('missingQuote', 'confirm', {'quoteId': 'ABSENT-' + uuid.uuid4().hex, 'expectedRevision': '1'}, '1002')]
        for label, operation, body, code in failures:
            failed = gateway.data('ficc.quote.' + operation, {'quotes': [body]})['results'][0]
            message = failed.get('Msg', '')
            check(failed['Code'] == code, 'errorCode-' + label)
            check(any('\u4e00' <= char <= '\u9fff' for char in message), 'chineseError-' + label)
            forbidden = [body['quoteId'], sample['securityId'], sample['institutionId'], sample['contactId'],
                         'INVALID-PRICE', 'gateway:', 'VALIDATION_FAILED', 'quoteId', 'contactId',
                         'institutionId', '请从下拉列表', '重新选择交易员']
            check(all(value not in message for value in forbidden if value), 'userMessageWithoutIds-' + label)
            check(bool(failed.get('error')), 'structuredErrorRetained-' + label)
        unchanged = get('trader', sample['quoteId'])
        check(unchanged['revision'] == sample['revision'] and unchanged['price'] == sample['price'],
              'rejectedUpdatesDoNotMutateQuote')
        stream=gateway.data('ficc.quote.stream.open',{})
        gateway.subscribe(stream['pushTopic'])
        cases=[('empty',[]),('bondCode',[condition('bondSearchText',primary.lower())]),
               ('bondName',[condition('bondSearchText',refs[primary]['securityName'])]),
               ('institution',[condition('institutionName',institution_name)]),
               ('owner',[condition('ownerSearchText',config['accounts']['trader']['username'].upper())]),
               ('multipleOwners',[condition('ownerSearchText',config['accounts'][r]['username']) for r in clients]),
               ('allThree',[condition('bondSearchText',primary),condition('institutionName',institution_name),condition('ownerSearchText',config['accounts']['trader']['username'])]),
               ('noOwner',[condition('ownerSearchText','no-such-owner-'+uuid.uuid4().hex)]),
               ('noBond',[condition('bondSearchText','no-such-bond')]),
               ('literalWildcard',[condition('institutionName',"%_'不存在")]),
               ('wrongBox',[condition('bondSearchText',institution_name)]),
               ('andConflict',[condition('bondSearchText',secondary),condition('securityId',[primary],'IN')])]
        alternatives = {}
        for area_type, field in enumerate(('region', 'city', 'district'), 1):
            areas = dm.rows(sql.SQL('SELECT administrative_code FROM {} WHERE deleted=0 AND area_type=%s '
                'AND administrative_code IS NOT NULL AND administrative_code<>%s ORDER BY area_uni_code LIMIT 1')
                .format(dm.table('area_info')), (area_type, attributes[primary].get(field) or ''))
            if areas:
                alternatives[field] = str(areas[0]['administrative_code'])
        additional, gaps = mixed_cases(attributes, primary, institution_name,
                                        config['accounts']['trader']['username'], '2.5123', alternatives)
        cases.extend(additional)
        report['coverageGaps'].extend(gaps)
        report['dmExpected'] = {code: {key: attrs.get(key) for key in
            ('bondRating', 'issuerRating', 'region', 'city', 'district')}
            for code, attrs in attributes.items()}
        for label, conditions in cases:
            filters={'conditions':conditions}
            wanted=expected_ids(fixtures, refs, owner_names, attributes, conditions)
            if label.startswith("mixed-") and not label.endswith("-miss"):
                check(bool(wanted), "nonEmptyOracle-" + label)
            direct=gateway.data('ficc.quote.query',{'ownerScope':'VISIBLE','filter':filters,'limit':1000})['quotes']
            check({q['quoteId'] for q in direct}&fixtures.keys()==wanted,'query-'+label)
            view='SEARCH-'+uuid.uuid4().hex
            opened=gateway.data('ficc.quote.view.open',{'viewId':view,'ownerScope':'VISIBLE','filter':filters,'pageSize':1000})
            state['views'].append(view)
            save()
            check({q['quoteId'] for q in opened['quotes']}&fixtures.keys()==wanted,'todayView-'+label)
            gateway.data('ficc.quote.view.close',{'viewId':view})
            state['views'].remove(view)
            save()
            history=[]
            request={'fromDate':today,'toDate':today,'ownerScope':'VISIBLE','filter':filters,'pageNumber':1,'pageSize':2}
            page=gateway.data('ficc.quote.history.search',request)
            history.extend(page['rows'])
            for number in range(2,(page['totalCount']+1)//2+1):
                assert number <= 100, '测试范围超过100页'
                request['pageNumber']=number
                history.extend(gateway.data('ficc.quote.history.search',request)['rows'])
            check({r['quote']['quoteId'] for r in history}&fixtures.keys()==wanted,'history-'+label)
            check(len(history)==page['totalCount'] and len({r['quote']['quoteId'] for r in history})==len(history),'historyPagination-'+label)
        # 已打开视图还须在真实修改后改变成员，防止只修复首次查询。
        observer = next(item for item in state['quotes'] if item['role']=='observer')
        view='SEARCH-LIVE-'+uuid.uuid4().hex
        filters={'conditions':[condition('bondSearchText',primary),condition('institutionName',institution_name),
                               condition('ownerSearchText',config['accounts']['observer']['username'])]}
        gateway.data('ficc.quote.view.open',{'viewId':view,'ownerScope':'VISIBLE','filter':filters,'pageSize':1000})
        state['views'].append(view)
        save()
        for index, should_contain in [(1,False),(0,True)]:
            institution, contact=selections[index]
            current=get('observer',observer['quoteId'])
            write('observer','update',{'quoteId':observer['quoteId'],'expectedRevision':current['revision'],
                  'institutionId':institution,'contactId':contact['contactId']})
            rows=gateway.data('ficc.quote.view.query',{'viewId':view,'pageNumber':1,'pageSize':1000})['quotes']
            check((observer['quoteId'] in {q['quoteId'] for q in rows})==should_contain,'liveViewMembership-'+str(should_contain))
            history=gateway.data('ficc.quote.history.search',{'filter':filters,'fromDate':today,'toDate':today,'pageNumber':1,'pageSize':1000})
            check((observer['quoteId'] in {r['quote']['quoteId'] for r in history['rows']})==should_contain,'historyLatestInstitution-'+str(should_contain))
        messages=gateway.drain()
        check(bool(messages),'realQuoteSubscriptionDelivered')
        gateway.data('ficc.quote.view.close',{'viewId':view})
        state['views'].remove(view)
        # 提醒服务共享字段目录，至少核对真实接口接受新条件且未命中时正确为空。
        notification=gateway.data('ficc.notification.query',{'readState':'ALL','limit':100,
            'filter':{'conditions':[condition('bondSearchText',primary),condition('institutionName',institution_name),condition('ownerSearchText','no-such-owner-'+uuid.uuid4().hex)]}})
        check(not notification['notifications'],'notificationAcceptsIndependentFields')
        report['passed']=True
    except Exception as error:
        report['error']=str(error)
        raise
    finally:
        failures=[]
        for view in list(state['views']):
            try: gateway.data('ficc.quote.view.close',{'viewId':view})
            except Exception as error: failures.append(str(error))
        for item in state['quotes']:
            try:
                qid=item.get('quoteId')
                if not qid:
                    found=db.by_client_id(item['clientQuoteId'])
                    qid=found[0]['id'] if found else None
                if not qid: continue
                current=get(item['role'],qid)
                if current['status']=='ACTIVE':
                    write(item['role'],'refer',{'quoteId':qid,'expectedRevision':current['revision']})
                    current=get(item['role'],qid)
                if current['status']!='DELETED':
                    write(item['role'],'delete',{'quoteId':qid,'expectedRevision':current['revision']})
                item['cleaned']=True
            except Exception as error: failures.append(str(error))
        save()
        report['cleanupErrors']=failures
        report['passed']=report['passed'] and not failures
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        for client in clients.values(): client.close()
        db.close()
        if dm is not None:
            dm.close()
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'cleanupErrors':failures}))

if __name__=='__main__':
    run()
