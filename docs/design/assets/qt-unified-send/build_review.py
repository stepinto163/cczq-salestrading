"""更新现有精简版并验证报文、DDL与原稿保留；不作业务验收。"""
from pathlib import Path
import hashlib
import importlib.util
import json
import re
import runpy
import xml.etree.ElementTree as ET

assets = Path(__file__).resolve().parent
design = assets.parent.parent
root = assets.parents[3]
source = design / 'QT上行报价询价回价-首期设计评审-20261226.md'
originals = list(design.glob('QT上行报价询价回价-原稿-20261226.*'))
originals += list((assets.parent / 'qt-unified-send-original-20261226').glob('*'))
before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in originals if path.is_file()}

runpy.run_path(str(assets / 'build_schema_review.py'), run_name='__main__')
runpy.run_path(str(assets / 'build_state_diagrams.py'), run_name='__main__')
runpy.run_path(str(assets / 'build_collaboration.py'), run_name='__main__')
# 示例统一按层级换行缩进；仅改变展示空白，保留字段、值和数组顺序。
content = source.read_text(encoding='utf-8')
content = re.sub(r'```json\n(.*?)\n```',
                 lambda match: '```json\n' + json.dumps(json.loads(match[1]), ensure_ascii=False, indent=2) + '\n```',
                 content, flags=re.S)
source.write_text(content, encoding='utf-8')
spec = importlib.util.spec_from_file_location('review_base', assets.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.SOURCE = source
base.render_document()
destination = source.with_suffix('.html')
html = destination.read_text(encoding='utf-8')
html = html.replace('FICC询价与多Venue交易 · Draft 01', 'QT上行报价询价回价 · 精简版')
html = html.replace('FICC 询价与交易', 'QT上行 · 精简版')
html = html.replace('概要＋详细设计<br>Draft 01 · 2026-12-26<br>评审稿，未实施', '精简版 · 2026-12-28<br>发送后端候选；CRM回传待开发')
html = html.replace('接口、表结构及参数为待评审草案。', '发送实现与验收见第10节；第1.1、8.0及8.8—8.14节外部HTTP协作及全量同步设计尚未实施。')
# 将完整字段字典折叠在原页面内，保留可检索内容，不另建说明文档。
html = re.sub(r'(<h4[^>]*>.*?</h4>)(.*?)(?=<h4|<h3|<h2)',
              r'<details><summary>\1</summary>\2</details>', html, flags=re.S)
html = html.replace('</style>', 'details{margin:12px 0;border:1px solid #d6e0ed;padding:0 14px}summary{cursor:pointer}summary h4{display:inline-block;margin:12px 0}@media print{details{display:block}details>*{display:block!important}}</style>')
destination.write_text(html, encoding='utf-8')

content=source.read_text(encoding='utf-8')
samples=[json.loads(block) for block in re.findall(r'```json\n(.*?)\n```',content,re.S)]
assert content.count('```')==len(samples)*2
assert len(re.findall(r'^#### \d+\. negotiation_|^#### \d+\. crm_',content,re.M))==13
assert not re.search(r'游标|\bcursor\b|nextCursor|afterSequence|"deliveryId"|"previewId"|sendBefore',content,re.I)

def walk(value):
    if isinstance(value,dict):
        assert not set(value)&{'quotaId','quotaIds','referState','relatedQuoteIds'}
        for field in ('error','parseError','referError'):
            if field in value: assert value[field] is None or isinstance(value[field],str)
        if 'quoteState' in value:
            assert all(k in value for k in ('messageId','quoteId','revision'))
            assert int(value['revision'])>0
        for child in value.values(): walk(child)
    elif isinstance(value,list):
        for child in value: walk(child)
for sample in samples:
    walk(sample)
    if 'Code' in sample:
        body=sample.get('Data',sample)
        if isinstance(body,dict):
            assert all('quotes' not in msg for msg in body.get('messages',[]))
requests={r['requestId']:r for r in samples if 'requestId' in r and 'Code' not in r}
replies={r['requestId']:r for r in samples if 'requestId' in r and 'Data' in r}
for number in range(1,4):
    assert set(requests[f'SEND-00{number}'])=={'requestId','messages'}
assert set(replies['SEND-001']['Data']['messages'][0])=={'messageId','state','revision'}
request_quotes=requests['SEND-QUOTE-001']['messages'][0]['quotes']
assert all('quoteId' not in q and 'revision' not in q for q in request_quotes)
group=replies['GET-Q-001']['Data']
assert group['messages'][0]['text']==requests['SEND-QUOTE-001']['messages'][0]['text']
assert [q['price'] for q in group['quotes']]==['2.90','1.80']
assert {q['quoteId'] for q in group['quotes']}=={'SQ-101','SQ-102'}
assert all(q['messageId']==group['messages'][0]['messageId'] for q in group['quotes'])
assert all(q['revision']=='2' for q in group['quotes']) and group['messages'][0]['revision']=='4'
assert requests['REF-ONE-001']['targets'][0]['quoteIds']==['SQ-101']
assert set(requests['REF-GROUP-001']['targets'][0])=={'messageId'}
assert [(q['quoteState'],q['revision']) for q in replies['REF-GROUP-001']['Data']['results']]==[('REFERRED','4'),('REFER_PENDING','3')]
parent_list=replies['LIST-001']['Data']
assert parent_list['totalCount']==1 and parent_list['quotes']==[]
opened=replies['STREAM-001']['Data']
first_page=replies['VIEW-001']['Data'];second_page=replies['PAGE-002']['Data']
assert opened['pushTopic']=='ficc.negotiation.report.'+opened['streamId']
assert first_page['streamId']==second_page['streamId']==opened['streamId']
for page in (first_page,second_page):
    assert page['sequence']=='0' and page['view']['totalCount']==2
    assert page['view']['ids']==[q['quoteId'] for q in page['quotes']]
    assert page['view']['pageSize']==len(page['quotes'])==1
    assert all(q['messageId'] in {m['messageId'] for m in page['messages']} for q in page['quotes'])
assert first_page['view']['ids']==['SQ-101'] and second_page['view']['ids']==['SQ-102']
updates=[r for r in samples if r.get('kind')=='UPDATE']
new=[r for r in updates if r['streamId']=='NS-NEW-001']
assert [r['sequence'] for r in new]==['2','3','4']
assert new[0]['messages'][0]['state']=='VENUE_ACCEPTED' and new[0]['messages'][0]['revision']=='4'
assert [q['revision'] for q in new[0]['quotes']]==['2','2']
for report,state,revision in zip(new[1:],('REFER_PENDING','REFERRED'),('3','4')):
    assert report['messages']==[] and len(report['quotes'])==1
    q=report['quotes'][0]
    assert (q['quoteId'],q['quoteState'],q['revision'])==('SQ-101',state,revision)
    assert report['views'][0]['ids']==['SQ-101','SQ-102']
    assert report['views'][0]['upsertIds']==['SQ-101']
changed=next(r for r in updates if r['streamId']=='NS-001')
assert changed['messages']==[] and changed['quotes'][0]['revision']=='3'
assert changed['quotes'][0]['quoteState']=='REFER_PENDING'
parsed=next(r for r in updates if r['streamId']=='NS-002')
assert parsed['messages'][0]['parseStatus']=='READY' and parsed['quotes'][0]['revision']=='1'
assert parsed['views'][0]['removeIds']==[parsed['messages'][0]['messageId']]
assert parsed['views'][0]['ids']==[parsed['quotes'][0]['quoteId']]
assert requests['STREAM-CLOSE-001']['streamId']==opened['streamId']
assert replies['STREAM-CLOSE-001']['Data']==replies['VIEW-CLOSE-001']['Data']=={}
# 策略七组示例形成同一条版本链；历史版本没有当前revision，删除也不新增配置版本。
policy_cases = ('POLICY-SAVE-001', 'POLICY-QUERY-001', 'POLICY-GET-001', 'POLICY-SAVE-002',
                'POLICY-VERSIONS-001', 'POLICY-ROLLBACK-001', 'POLICY-DELETE-001')
assert all(key in requests and key in replies for key in policy_cases)
first_config = requests['POLICY-SAVE-001']['config']
second_config = requests['POLICY-SAVE-002']['config']
assert 'policyId' not in requests['POLICY-SAVE-001'] and 'revision' not in requests['POLICY-SAVE-001']
assert replies['POLICY-QUERY-001']['Data']['items'][0]['config'] == first_config
assert replies['POLICY-GET-001']['Data']['config'] == first_config
history = replies['POLICY-VERSIONS-001']['Data']
assert history['totalCount'] == 2
assert [row['version'] for row in history['items']] == ['2', '1']
assert all('revision' not in row for row in history['items'])
assert [row['config'] for row in history['items']] == [second_config, first_config]
for request_id, version, revision in (('POLICY-SAVE-001', '1', '1'), ('POLICY-SAVE-002', '2', '2'),
                                     ('POLICY-ROLLBACK-001', '3', '3'), ('POLICY-DELETE-001', '3', '4')):
    data = replies[request_id]['Data']
    assert set(data) == {'policyId', 'version', 'revision', 'updateTime'}
    assert (data['policyId'], data['version'], data['revision']) == ('SP-001', version, revision)
assert requests['POLICY-SAVE-002']['revision'] == '1'
assert requests['POLICY-ROLLBACK-001']['revision'] == '2' and requests['POLICY-ROLLBACK-001']['version'] == '1'
assert requests['POLICY-DELETE-001']['revision'] == '3'
# 双向目录示例按人员计数；身份歧义时不把候选的CRM关联当作已确定的结果。
directory_cases = ('CRM-VENUE-CONTACT-001', 'CRM-VENUE-ORG-001', 'VENUE-RESOLVE-NICK-001',
                   'VENUE-RESOLVE-NUMBER-001', 'VENUE-RESOLVE-MISSING-001',
                   'VENUE-RESOLVE-UNMAPPED-001', 'VENUE-RESOLVE-AMBIGUOUS-001')
assert all(key in requests and key in replies for key in directory_cases)
contact_directory = replies['CRM-VENUE-CONTACT-001']['Data']
org_directory = replies['CRM-VENUE-ORG-001']['Data']
assert contact_directory['totalCount'] == len(contact_directory['items']) == 1
assert org_directory['totalCount'] == len(org_directory['items']) == 2
assert len(contact_directory['items'][0]['addresses']) == 2
nick_result = replies['VENUE-RESOLVE-NICK-001']['Data']
assert nick_result == replies['VENUE-RESOLVE-NUMBER-001']['Data']
assert nick_result['identities'] == contact_directory['items']
assert (nick_result['identityStatus'], nick_result['crmStatus']) == ('MATCHED', 'CONTACT')
for request_id, identity_status, count in (('VENUE-RESOLVE-MISSING-001', 'NOT_FOUND', 0),
                                          ('VENUE-RESOLVE-UNMAPPED-001', 'MATCHED', 1),
                                          ('VENUE-RESOLVE-AMBIGUOUS-001', 'AMBIGUOUS', 2)):
    data = replies[request_id]['Data']
    assert data['identityStatus'] == identity_status and len(data['identities']) == count
    assert data['crmStatus'] == 'UNMAPPED' and data['crmLinks'] == []
assert all(row['crmLinks'] for row in replies['VENUE-RESOLVE-AMBIGUOUS-001']['Data']['identities'])
for link in re.findall(r'\]\(([^)]+)\)', content):
    if not link.startswith(('http:', 'https:', '#')):
        assert (design / link.split('#')[0]).exists(), link
columns = None
for line in content.splitlines():
    if line.startswith('|'):
        columns = line.count('|') if columns is None else columns
        assert line.count('|') == columns, line
    else:
        columns = None
for name in ('architecture', 'policy-collaboration', 'send-state', 'quote-state', 'parse-flow', 'refer-flow', 'refer-state', 'er-business', 'er-venue', 'er-policy', 'subsystem-collaboration', 'crm-sync-flow', 'crm-http-interaction'):
    ET.parse(assets / (name + '.svg'))
    assert (assets / (name + '.png')).exists()
anchors = set(re.findall(r'id="([^"]+)"', html))
assert all(value in anchors for value in re.findall(r'href="#([^"]+)"', html))
assert len(re.findall(r'<details>', html)) == 13

sql=(assets/'schema-review.sql').read_text(encoding='utf-8')
assert 'quote_send_' not in sql and 'quota_id' not in sql
assert 'refer_state' not in sql
assert 'quote_revision' in sql and 'entity_type' in sql and 'latest_operation_key' in sql
assert '不增加protocolVersion' in content and '数据迁移' in html
assert before=={path:hashlib.sha256(path.read_bytes()).hexdigest() for path in before}
assert requests['CRM-DIRECTORY-001'].get('crmOrgId') is None
assert replies['CRM-DIRECTORY-001']['Data']['items'][0]['crmLinks'] == []
assert requests['CRM-LINK-001']['crmLinkId'] == requests['CRM-LINK-002']['crmLinkId']
assert requests['CRM-LINK-002']['status'] == 'REVOKED'
assert int(requests['CRM-LINK-002']['revision']) > int(requests['CRM-LINK-001']['revision'])
assert replies['CRM-LINK-003']['Data']['reason'] == 'REVISION_CONFLICT'
assert 'CRMSvr是FICC内部服务' in content and '回传协议见8.9，全量/增量/对账' in content
# 只校对设计报文及其数学关系，不模拟业务实现或声称端到端验收。
full = requests['CRM-FULL-BEGIN-001']
full_page = requests['CRM-FULL-PAGE-001']
assert full['syncId'] == full_page['syncId'] == requests['CRM-FULL-COMMIT-001']['syncId']
assert full['syncId'] == requests['CRM-FULL-GET-001']['syncId']
assert len(full_page['items']) == full['totalCount'] == 2
assert len({row['crmLinkId'] for row in full_page['items']}) == full['totalCount']
assert all(int(row['sourceVersion']) <= int(full['snapshotVersion']) for row in full_page['items'])
assert all(row['status'] == 'CONFIRMED' for row in full_page['items'])
canonical = json.dumps(sorted(full_page['items'], key=lambda row: row['crmLinkId']), ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
assert hashlib.sha256(canonical).hexdigest() == full['checksum']
assert replies['CRM-FULL-COMMIT-001']['Data']['state'] == 'APPLYING'
assert replies['CRM-FULL-GET-001']['Data']['state'] == 'COMPLETED'
assert replies['CRM-FULL-GET-001']['Data']['appliedFullVersion'] == full['snapshotVersion']
assert int(requests['CRM-LINK-001']['sourceVersion']) <= int(full['snapshotVersion'])
assert int(requests['CRM-LINK-002']['sourceVersion']) > int(full['snapshotVersion'])
assert requests['CRM-LINK-001']['crmLinkId'] == full_page['items'][0]['crmLinkId']
assert requests['DIRECTORY-SNAPSHOT-PAGE-001']['snapshotId'] == replies['DIRECTORY-SNAPSHOT-OPEN-001']['Data']['snapshotId']
assert replies['DIRECTORY-SNAPSHOT-PAGE-001']['Data']['totalCount'] == replies['DIRECTORY-SNAPSHOT-OPEN-001']['Data']['totalCount']
assert requests['DIRECTORY-SNAPSHOT-CLOSE-001']['snapshotId'] == requests['DIRECTORY-SNAPSHOT-PAGE-001']['snapshotId']
late = replies['CRM-LINK-LATE-004']['Data']
assert requests['CRM-LINK-LATE-004']['status'] == 'CONFIRMED'
assert late['status'] == 'REVOKED' and late['result'] == 'STALE'
assert int(requests['CRM-LINK-LATE-004']['sourceVersion']) <= int(late['appliedFullVersion'])
assert late['appliedFullVersion'] == full['snapshotVersion']
for route in ('venue-directory/query', 'venue-directory/resolve', 'venue-directory/snapshot', 'venue-links/save', 'venue-links/sync'):
    assert 'POST /api/v1/crm/' + route in content
assert '不另建HTTP接口' not in content
assert '外部CRM采用现有GW/DPS协议' not in content
assert '外部CRM是独立系统，统一通过HTTP API接入' in content
assert '202' in content and '不要求CRM开放回调口' in content
print(f'{len(samples)}段JSON、HTTP路由/状态、独立版本/全量摘要及CRM示例、13表/21FK、13图及原稿哈希通过；未运行产品或DDL。')
