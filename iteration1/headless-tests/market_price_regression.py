"""V1.8.8原报价展示、共享档位排序及提醒的真实接口回归；不操作UI。"""
import argparse
import json
import time
import uuid
from collections import Counter
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
from psycopg2 import sql
from cgws_ficc_tests.database import Database
from cgws_ficc_tests.transport import Gateway


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--security', default='2228017.IB')
    parser.add_argument('--cleanup', action='store_true')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    if not config.get('allowWrites'):
        raise RuntimeError('该回归需要allowWrites=true')
    state = json.loads(args.state.read_text(encoding='utf-8')) if args.state.exists() else {'ids': [], 'checks': [], 'inputs': {}}
    if state['ids'] and not args.cleanup:
        raise RuntimeError('已有测试台账，请先清理，禁止重复创建')
    report = {'realGateway': True, 'realCalculator': True, 'uiTested': False,
              'passed': False, 'checks': state['checks']}
    g = Gateway(config['gateway'], config['accounts']['trader'], lambda x: None)
    db = Database(config['databases']['ficc'], 5000)
    views = []
    def save():
        args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    def check(ok, name):
        if not ok:
            raise AssertionError(name)
        state['checks'].append(name)
        save()
    def get(qid):
        return g.data('ficc.quote.get', {'quoteId': qid})['quote']
    def write(op, qid=None, fields=None):
        body = fields or {'quoteId': qid, 'expectedRevision': get(qid)['revision']}
        result = g.data('ficc.quote.' + op, {'quotes': [body], 'requestId': 'PRICE-TEST-' + uuid.uuid4().hex})['results'][0]
        if result['Code'] != '0000':
            raise AssertionError(op + ': ' + result.get('Msg', '操作失败'))
        if op == 'create':
            state['ids'].append(result['quoteId'])
            state['inputs'][result['quoteId']] = fields
            save()
        return result['quoteId']
    def prices(mode='FULL', depth=None):
        body = {'securityIds': [args.security], 'mode': mode}
        if depth is not None:
            body['depth'] = depth
        return g.data('ficc.price.query', body)['prices'][0]['marketData']['NoMDEntries']
    def identifier(entry):
        return entry['MDEntryID'].removeprefix('FICC:')
    def wait(predicate, label, seconds=30):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(.4)
        raise AssertionError(label)
    def preference(values):
        current = g.data('ficc.notification.preference.get', {})['preference']
        g.data('ficc.notification.preference.save', {'expectedRevision': current['revision'], **values})
    def notification_ids():
        rows = g.data('ficc.notification.query', {'limit': 1000, 'readState': 'ALL'})['notifications']
        return {qid for row in rows if row['securityId'] == args.security for reason in row['reasons']
                if reason['type'] == 'MY_BEST' for qid in reason['quoteIds']}
    def comparison(entry):
        # 测试预期使用计算器实际返回的既有收益率字段，验证后端档位；客户端不再自行计算名次。
        value = entry.get('YieldToExecution') if ref['hasExerciseOption'] else None
        return Decimal(value if value is not None else entry['Yield'])
    def expected_best(entries, quotes):
        buckets = {qid: (q['side'], q['quoteType'], q.get('yieldType'), q['settlType']) for qid, q in quotes.items()}
        counts, first, selected = Counter(buckets.values()), {}, set()
        for entry in entries:
            qid = identifier(entry)
            bucket = buckets[qid]
            if counts[bucket] < 2:
                continue
            value = comparison(entry)
            first.setdefault(bucket, value)
            if first[bucket] == value:
                selected.add(qid)
        return selected
    def verify_entries(entries, name):
        for entry in entries:
            qid = identifier(entry)
            original = state['inputs'][qid]
            assert entry['MDEntryPx'] == original['price'], '原价字符串被改写'
            assert entry['PriceType'] == {'1': '3', '2': '1', '3': '2'}[original['quoteType']], '计价方式错误'
            expected_flag = ('0' if original['yieldType'] == '2' else '1') if original['quoteType'] == '1' else None
            assert entry.get('ExerciseFlag') == expected_flag, '原收益率类型错误'
            assert 'comparableYield' not in entry and 'comparableYieldType' not in entry, '新比较字段未移除'
            assert int(entry['MDPriceLevel']) > 0, '档位缺失或无效'
        check(bool(entries), name)
    try:
        if not args.cleanup:
            active = db.rows(sql.SQL("SELECT count(*) AS n FROM {} WHERE security_id=%s AND status='ACTIVE'").format(db.table('quotes')), (args.security,))
            if active[0]['n']:
                raise RuntimeError('该券已有有效报价，禁止影响已有业务，请选其他真实券')
            ref = g.data('ficc.base.get', {'kind': 'SECURITY', 'ids': [args.security]})['records'][0]
            check(isinstance(ref['hasExerciseOption'], bool), '真实Base资料提供债券与含权属性')
            report['securityId'] = args.security
            report['embeddedOption'] = ref['hasExerciseOption']
            tie_price = '101.333000' if ref['hasExerciseOption'] else '130.000000'
            specifications = [('2', None, tie_price), ('2', None, tie_price),
                ('2', None, '100.5000'), ('3', None, '103.893400'), ('1', '1', '3.2586')]
            if ref['hasExerciseOption']:
                specifications.append(('1', '2', '-1.2294'))
            contacts = g.data('ficc.base.query', {'kind': 'CONTACT', 'limit': 100})['records']
            contacts = list({r['contactId']: r for r in contacts if r.get('institutionId') or r.get('institutionIds')}.values())
            if len(contacts) < 12:
                raise RuntimeError('真实CRM联系人不足12位')
            previous = g.data('ficc.notification.preference.get', {})['preference']
            switches = ('watchlistEnabled', 'filterGroupEnabled', 'counterQuoteEnabled', 'myBestEnabled')
            state['preference'] = {k: previous[k] for k in switches}
            save()
            preference({k: k == 'myBestEnabled' for k in switches})
            for domain in ('price', 'notification'):
                stream = g.data('ficc.'+domain+'.stream.open', {})
                g.subscribe(stream['pushTopic'])
            index = 0
            for side in ('1', '2'):
                for quote_type, yield_type, price in specifications:
                    contact = contacts[index]
                    fields = {'securityId': args.security, 'institutionId': contact.get('institutionId') or contact['institutionIds'][0],
                        'contactId': contact['contactId'], 'side': side, 'quoteType': quote_type, 'price': price,
                        'settlType': '2', 'quantity': str(3000 + index*100), 'clientQuoteId': 'PRICE-TEST-'+uuid.uuid4().hex,
                        'tradeDate': str(datetime.now(timezone(timedelta(hours=8))).date())}
                    if yield_type:
                        fields['yieldType'] = yield_type
                    qid = write('create', fields=fields)
                    write('confirm', qid)
                    index += 1
            def complete():
                entries = prices()
                return entries if {identifier(e) for e in entries} == set(state['ids']) else None
            full = wait(complete, '真实计算器未能完成全部报价换算', 60)
            verify_entries(full, 'FULL本轮所有报价计价方式均保留原价与精度')
            quotes = {qid: get(qid) for qid in state['ids']}
            for side in ('1','2'):
                rows = [e for e in full if e['MDEntryType'] == ('0' if side == '1' else '1')]
                values = [comparison(e) for e in rows]
                check(values == sorted(values, reverse=side=='2'), 'Bid收益率升序' if side=='1' else 'Ofr收益率降序')
                clean = [e for e in rows if state['inputs'][identifier(e)]['price'] == tie_price]
                check(len(clean)==2 and comparison(clean[0]) == comparison(clean[1]), '相同净价收益率并列-'+side)
                check(any(comparison(e) < 0 for e in clean), '真实净价换算产生负收益率但原价仍正确-'+side)
                check(clean[0]['MDPriceLevel']==clean[1]['MDPriceLevel'], '相同收益率共享MDPriceLevel-'+side)
                ranks = {value: index+1 for index,value in enumerate(dict.fromkeys(values))}
                check(all(int(e['MDPriceLevel'])==ranks[comparison(e)] for e in rows), '档位按收益率递增且并列不占新档-'+side)
                check(quotes[identifier(clean[0])]['updateTime'] >= quotes[identifier(clean[1])]['updateTime'], '并列最新更新时间优先-'+side)

            for mode, depth in [('BEST',None), ('DEPTH',1), ('DEPTH',2)]:
                entries = prices(mode, depth)
                verify_entries(entries, mode+str(depth)+'保留原价与计价方式')
                expected = set()
                for side in ('0','1'):
                    rows = [e for e in full if e['MDEntryType']==side]
                    levels = list(dict.fromkeys(comparison(e) for e in rows))[:depth or 1]
                    expected.update(identifier(e) for e in rows if comparison(e) in levels)
                check({identifier(e) for e in entries}==expected, mode+str(depth)+'按收益率选档并保留并列')
            for mode in ('FULL','BEST'):
                view = 'PRICE-TEST-'+uuid.uuid4().hex
                opened = g.data('ficc.price.view.open', {'viewId':view,'mode':mode,'pageSize':20,
                    'filter': {'market':ref['market'],'conditions':[{'field':'securityId','operator':'EQ','value':args.security}]}})
                views.append(view)
                books = opened['books']
                verify_entries(books[0]['marketData']['NoMDEntries'], '行情view.open '+mode+'真实返回')
            for qid,q in quotes.items():
                stored = db.quote(qid)
                check(q['price']==state['inputs'][qid]['price'] and stored['price']==Decimal(q['price'])
                    and stored['quote_type']==q['quoteType'],
                    '数据库与quote.get保留原报价-'+str(state['ids'].index(qid)+1))
            expected = expected_best(full, quotes)
            wait(lambda: notification_ids()==expected, 'NotificationSvr最优报价集合不一致')
            check(True, 'Quote到Notification真实同步按收益率选最优及并列')
            g.drain()
            qid = state['ids'][0]
            write('update', fields={'quoteId':qid, 'expectedRevision':get(qid)['revision'], 'quantity':'4321'})
            messages = []
            def pushed():
                messages.extend(g.drain())
                return any(identifier(e)==qid and e.get('MDEntrySize')=='4321' for e in find_entries(messages))
            wait(pushed, '订阅没有收到修改后的真实行情条目')
            pushed_entries = [e for e in find_entries(messages) if identifier(e) in state['inputs']]
            verify_entries(pushed_entries, '真实行情推送保留原价及共享档位且无新比较字段')
            report['example'] = {key: next(e for e in prices() if identifier(e)==qid).get(key)
                for key in ('MDEntryPx','PriceType','ExerciseFlag','MDPriceLevel','Yield','YieldToExecution','NetPrice','DirtyPrice')}
            for target in [q for q in expected if state['inputs'][q]['side']=='1']:
                write('refer', target)
            remaining = {qid:get(qid) for qid in state['ids'] if get(qid)['status']=='ACTIVE'}
            latest = prices()
            next_best = expected_best(latest, remaining)
            wait(lambda: notification_ids()==next_best, '撤销后NotificationSvr未切换最优报价')
            check(True, '撤销最优报价后价格簿与提醒重新选档')
            check(int(report['example']['MDPriceLevel']) > 0, '更新后档位有效')
            report['passed'] = True
    except Exception as error:
        report['failure'] = str(error)
        raise
    finally:
        cleanup_errors = []
        for qid in state['ids']:
            try:
                q = get(qid)
                if q['status']=='ACTIVE':
                    write('refer', qid)
                if get(qid)['status']!='DELETED':
                    write('delete', qid)
            except Exception as error:
                cleanup_errors.append(type(error).__name__)
        if 'preference' in state:
            try:
                preference(state['preference'])
            except Exception as error:
                cleanup_errors.append('preference:'+type(error).__name__)
        for view in views:
            g.request('ficc.price.view.close', {'viewId':view})
        report.update(created=len(state['ids']), cleanupComplete=not cleanup_errors, cleanupErrors=cleanup_errors)
        state['cleanupComplete'] = not cleanup_errors
        save()
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        db.close()
        g.close()
    print(json.dumps({'passed':report.get('passed',False), 'checks':len(state['checks']), 'cleanupComplete':not cleanup_errors}))


def find_entries(value):
    if isinstance(value, dict):
        if 'MDEntryID' in value:
            yield value
        for nested in value.values():
            yield from find_entries(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from find_entries(nested)


if __name__ == '__main__':
    run()
