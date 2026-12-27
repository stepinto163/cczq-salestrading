"""维护唯一首期设计入口及兼容旧链接，校验文档而非业务行为。"""
from pathlib import Path
import importlib.util
import json
import re
import runpy
import xml.etree.ElementTree as ET

assets = Path(__file__).resolve().parent
design = assets.parent.parent
source = design/'QT上行报价询价回价-首期设计评审-20261226.md'
alias = design/'QT统一上行发送接口-三场景报文评审-20261226.md'
runpy.run_path(str(assets/'build_schema_review.py'), run_name='__main__')
schema_document = source.read_text(encoding='utf-8')
assert len(re.findall(r'^## 9\.', schema_document, re.M)) == 1
assert len(re.findall(r'^## 10\.', schema_document, re.M)) == 1
schema_section = schema_document.split('## 9. 关系表设计与ER图', 1)[1].split('## 10. 待确认与验收', 1)[0]
schema_tables = re.findall(r'^#### \d+\. ([a-z_]+)$', schema_section, re.M)
assert len(schema_tables) == 13 and len(set(schema_tables)) == 13
runpy.run_path(str(assets/'build_state_diagrams.py'), run_name='__main__')
spec = importlib.util.spec_from_file_location('review_base', assets.parent/'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.SOURCE = source
base.render_document()
destination = source.with_suffix('.html')
html = destination.read_text(encoding='utf-8')
html = html.replace('FICC询价与多Venue交易 · Draft 01','QT上行报价询价回价 · 精简版')
html = html.replace('FICC 询价与交易','QT上行首期设计')
html = html.replace('概要＋详细设计<br>Draft 01','精简版<br>统一发送、列表与策略')
destination.write_text(html,encoding='utf-8')
alias.with_suffix('.html').write_text('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
    '<meta http-equiv="refresh" content="0; url='+destination.name+'">'
    '<title>方案已合并</title></head><body><p>本稿已合并至唯一首期方案：'
    '<a href="'+destination.name+'">QT上行报价、询价、回价：首期设计方案</a>。'
    '如未自动跳转，请点击链接。</p></body></html>',encoding='utf-8')
for path in [source,alias]:
    content = path.read_text(encoding='utf-8')
    blocks = re.findall(r'```json\n(.*?)\n```',content,re.S)
    for value in blocks:
        json.loads(value)
    assert content.count('```') == 2*len(blocks)
    for link in re.findall(r'\]\(([^)]+)\)',content):
        if not link.startswith(('https:','http:','#')):
            assert (path.parent/link.split('#')[0]).exists(), link
    columns = None
    for line in content.splitlines():
        if line.startswith('|'):
            columns = line.count('|') if columns is None else columns
            assert line.count('|') == columns
        else:
            columns = None
    print(path.name, len(blocks), 'JSON samples checked')
for name in ['architecture','policy-collaboration','send-state','quote-state','parse-flow','refer-flow','er-business','er-venue','er-policy']:
    ET.parse(assets/(name+'.svg'))
    assert (assets/(name+'.png')).exists()
ids=set(re.findall(r'id="([^"]+)"',html))
assert all(value in ids for value in re.findall(r'href="#([^"]+)"',html))
assert '"previewId"' not in source.read_text(encoding='utf-8')
assert '"contactId"' not in source.read_text(encoding='utf-8')
current = source.read_text(encoding='utf-8')
assert not re.search(r'"source"|"quoteRefs"|"relations"|SOURCE_VERSION_CONFLICT|source\.origin|source\.entry', current)
# 三场景同一结构；引用只保存ID，不恢复旧来源版本/关系角色合同。
samples = [json.loads(value) for value in re.findall(r'```json\n(.*?)\n```', current, re.S)]
send_requests = [value for value in samples if value.get('requestId') in ('SEND-001', 'SEND-002', 'SEND-003') and 'Code' not in value]
assert len(send_requests) == 3
for value in send_requests:
    assert set(value) == {'requestId', 'messages'}
    for item in value['messages']:
        assert {'recipient', 'text', 'relatedQuoteIds'} <= set(item)
        assert set(item) <= {'recipient', 'text', 'relatedQuoteIds', 'validUntilTime'}
        assert set(item['recipient']) == {'venue', 'addressType', 'address'}
        assert all(isinstance(quote_id, str) for quote_id in item['relatedQuoteIds'])
# 同一消息在应答、查询和推送中保留相同业务字段，不再拆成两个ID。
quote_request = next(value for value in samples if value.get('requestId') == 'SEND-QUOTE-001')
assert set(quote_request) == {'requestId', 'messages'}
for item in quote_request['messages']:
    assert set(item) == {'recipient', 'text', 'relatedQuoteIds', 'quotes'}
    assert item['quotes'] and item['quotes'][0]['price'] == '2.90'
    assert '2.90' in item['text']
    assert not {'elementsSource', 'parseStatus', 'parseError'} & set(item)
removed_keys = {'deliveryId', 'clientDeliveryId', 'deliveries', 'batchId', 'eventId', 'eventType',
                'cause', 'late', 'venueOperationStatus', 'notificationStatus', 'receipt',
                'directoryVersion', 'hasMore', 'linkStatus'}
message_fields = {'messageId', 'originalRequestId', 'itemNumber', 'recipient', 'text',
                  'quotes', 'elementsSource', 'parseStatus', 'parseError',
                  'relatedQuoteIds', 'validUntilTime', 'state', 'revision', 'createTime', 'sentTime', 'updateTime', 'error'}
requests_by_id = {value['requestId']: value for value in send_requests}
identity_by_message = {}
def check_structure(value, send_response=False):
    if isinstance(value, list):
        for child in value:
            check_structure(child, send_response)
    elif isinstance(value, dict):
        assert not (removed_keys & set(value)), removed_keys & set(value)
        if 'messageId' in value and 'state' in value:
            if send_response:
                # 本次发送应答已有请求上下文，只返回生成的ID及当前状态。
                assert set(value) == {'messageId', 'state', 'revision'}
            else:
                assert message_fields - {'validUntilTime'} <= set(value) <= message_fields
                assert value['elementsSource'] == 'PARSER'
                assert value['parseStatus'] in {'PENDING', 'READY'}
                assert value['parseError'] is None
                if value['parseStatus'] == 'PENDING':
                    assert value['quotes'] == []
                elif value['messageId'] == 'SM-002-1':
                    assert value['quotes'][0]['price'] == '2.92'
                    assert value['quotes'][0]['side'] == '1'
                quota_ids = [row['quotaId'] for row in value['quotes']]
                assert len(set(quota_ids)) == len(quota_ids)
                for row in value['quotes']:
                    assert {'quotaId', 'referState', 'referError', 'canRefer', 'referUnavailableReason'} <= set(row)
                    assert 'itemId' not in row and 'quoteId' not in row
                request = requests_by_id[value['originalRequestId']]
                original = request['messages'][value['itemNumber'] - 1]
                for key in ('recipient', 'text', 'relatedQuoteIds', 'validUntilTime'):
                    assert value.get(key) == original.get(key), (value['messageId'], key)
                identity = (value['originalRequestId'], value['itemNumber'])
                assert identity_by_message.setdefault(value['messageId'], identity) == identity
            assert int(value['revision']) > 0
        for child in value.values():
            check_structure(child, send_response)
for value in samples:
    send_response = 'Code' in value and value.get('requestId') in requests_by_id
    if send_response:
        rows = value['Data']['messages']
        assert len(rows) == len(requests_by_id[value['requestId']]['messages'])
        for item_number, row in enumerate(rows, 1):
            identity = (value['requestId'], item_number)
            assert identity_by_message.setdefault(row['messageId'], identity) == identity
    check_structure(value, send_response)
# 当前页包含报价行或无明细消息占位行；明细数组不再假定全组。
for value in samples:
    for view in value.get('views', []):
        assert set(view) == {'viewId', 'pageNumber', 'pageSize', 'totalCount', 'ids', 'upsertIds', 'removeIds'}
        assert not set(view['upsertIds']) & set(view['removeIds'])
        assert set(view['upsertIds']) <= ({quote['quotaId'] for row in value['messages'] for quote in row['quotes']} | {row['messageId'] for row in value['messages'] if not row['quotes']})
        assert len(view['ids']) <= view['pageSize']
        assert len(view['ids']) <= view['totalCount']
assert '精简版' in current and '今天版' not in current
assert '成交后自动撤销不在本期配置、接口或执行范围' in current
assert 'EMS调用进程内纯内存函数' not in current
assert '本次命中策略' not in current
assert '本次采用的策略版本及配置快照' not in current
assert 'sendBefore' not in current
assert not re.search(r'"(?:TimeInForce|timeInForce)"\s*:', current)
assert '策略管理首期不需要stream/view' in current
assert '首期使用send、sendQuote及单笔/整组Refer' in current
assert '后续可选：byPolicy（首期不实现）' in current
assert '即使用户未修改正文，也提交其确认的文本' in current
assert not any(value.get('requestId') == 'SEND-POLICY-001' for value in samples)
# 稳定明细ID、单笔/整组范围和逐笔Refer应答引用同一个已展示的两券组。
group = next(value['Data']['messages'][0] for value in samples if value.get('requestId') == 'GET-Q-001')
quota_ids = {row['quotaId'] for row in group['quotes']}
assert len(quota_ids) == 2 and len(group['text'].splitlines()) == 2
for request_id in ('REF-ONE-001', 'REF-GROUP-001'):
    request = next(value for value in samples if value.get('requestId') == request_id and 'Code' not in value)
    assert set(request) == {'requestId', 'targets'}
    for target in request['targets']:
        assert target['messageId'] == group['messageId']
        assert set(target) <= {'messageId', 'quotaIds'}
        if request_id == 'REF-ONE-001':
            assert len(target['quotaIds']) == 1 and set(target['quotaIds']) <= quota_ids
        else:
            assert 'quotaIds' not in target
reply = next(value for value in samples if value.get('requestId') == 'REF-GROUP-001' and 'Code' in value)
assert {row['quotaId'] for row in reply['Data']['results']} == quota_ids
assert all(row['messageId'] == group['messageId'] and row['referState'] == 'PENDING' for row in reply['Data']['results'])
assert 'ACCEPTED的持久化边界' not in current
# 配置例子相互衔接；删除使用已读取版本，不影响已发送消息。
policy_create = next(value for value in samples if value.get('requestId') == 'POLICY-SAVE-001' and 'Code' not in value)
policy_saved = next(value['Data'] for value in samples if value.get('requestId') == 'POLICY-SAVE-001' and 'Code' in value)
policy_delete = next(value for value in samples if value.get('requestId') == 'POLICY-DELETE-001')
assert 'policyId' not in policy_create and 'revision' not in policy_create
assert policy_delete['policyId'] == policy_saved['policyId']
assert policy_delete['revision'] == policy_saved['revision']
# 时限在发送、查单及迟到回执中不变化，例中先发出、后到期，不伪装未发出。
from datetime import datetime
late_row = next(value['messages'][0] for value in samples if value.get('kind') == 'UPDATE')
assert datetime.fromisoformat(late_row['createTime']) < datetime.fromisoformat(late_row['sentTime'])
assert datetime.fromisoformat(late_row['sentTime']) < datetime.fromisoformat(late_row['validUntilTime'])
assert datetime.fromisoformat(late_row['validUntilTime']) < datetime.fromisoformat(late_row['updateTime'])
# 解析推送只补要素及记录版本，保留已到达的QT状态和原始发送内容。
updates = [value for value in samples if value.get('kind') == 'UPDATE']
assert len(updates) == 2
before, after = (value['messages'][0] for value in updates)
assert int(updates[1]['sequence']) > int(updates[0]['sequence'])
assert int(after['revision']) > int(before['revision'])
assert before['parseStatus'] == 'PENDING' and after['parseStatus'] == 'READY'
assert updates[0]['views'][0]['ids'] == [before['messageId']]
assert updates[1]['views'][0]['removeIds'] == [before['messageId']]
assert after['quotes'][0]['canRefer'] is True
assert after['quotes'][0]['referUnavailableReason'] is None
for key in message_fields - {'quotes', 'parseStatus', 'revision', 'updateTime'}:
    assert before[key] == after[key], key
review_paths = [source, *design.glob('FICC*20261226.md'), *design.glob('FIX*20261226.md')]
for path in review_paths:
    content = path.read_text(encoding='utf-8')
    # 用户确认统一页码分页；禁止旧协议随文档重新生成而恢复。
    assert not re.search(r'游标|\bcursor\b|nextCursor|afterSequence|untilSequence|nextAfterSequence|EVENT_CURSOR_EXPIRED', content, re.I), path.name
    for value in re.findall(r'```json\n(.*?)\n```', content, re.S):
        json.loads(value)
    page = path.with_suffix('.html').read_text(encoding='utf-8')
    anchors = set(re.findall(r'id="([^"]+)"', page))
    assert all(value in anchors for value in re.findall(r'href="#([^"]+)"', page)), path.name
print('文档、链接、HTML及九份SVG已检查；关系模型未执行DDL，非业务端到端测试')
