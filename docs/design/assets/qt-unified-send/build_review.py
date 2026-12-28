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
html = html.replace('FICC 询价与交易', 'QT上行 · 当前实现')
html = html.replace('概要＋详细设计<br>Draft 01 · 2026-12-26<br>评审稿，未实施', '精简版 · V1.10.80＋协议评审<br>2026-12-28 · 新格式未实施')
html = html.replace('接口、表结构及参数为待评审草案。', '接口沿用V1.10.76，结构沿用V1.10.77，Refer台账沿用V1.10.78，两层业务状态按V1.10.80核对；第6.0节新协议不返回referState，尚未实施；验收范围见正文末节。')
# 将完整字段字典折叠在原页面内，保留可检索内容，不另建说明文档。
html = re.sub(r'(<h4[^>]*>.*?</h4>)(.*?)(?=<h4|<h3|<h2)',
              r'<details><summary>\1</summary>\2</details>', html, flags=re.S)
html = html.replace('</style>', 'details{margin:12px 0;border:1px solid #d6e0ed;padding:0 14px}summary{cursor:pointer}summary h4{display:inline-block;margin:12px 0}@media print{details{display:block}details>*{display:block!important}}</style>')
destination.write_text(html, encoding='utf-8')

content = source.read_text(encoding='utf-8')
samples = [json.loads(block) for block in re.findall(r'```json\n(.*?)\n```', content, re.S)]
assert content.count('```') == len(samples) * 2
assert len(re.findall(r'^#### \d+\. quote_|^#### \d+\. crm_', content, re.M)) == 13
assert not re.search(r'游标|\bcursor\b|nextCursor|afterSequence|"deliveryId"|"previewId"|sendBefore', content, re.I)

def walk(value):
    if isinstance(value, dict):
        for field in ('error', 'parseError', 'referError'):
            if field in value:
                assert value[field] is None or isinstance(value[field], str), field
        if 'quotaId' in value:
            assert 'itemId' not in value and 'quoteId' not in value
        for child in value.values():
            walk(child)
    elif isinstance(value, list):
        for child in value:
            walk(child)

for sample in samples:
    walk(sample)
# 新协议示例不得泄露旧referState；旧格式校验继续保留。
new_section = content.split('### 6.0 ', 1)[1].split('### 6.1 ', 1)[0]
new_reports = [json.loads(block) for block in re.findall(r'```json\n(.*?)\n```', new_section, re.S)]
assert len(new_reports) == 3
assert all('"referState"' not in json.dumps(row) for row in new_reports)
assert [row['sequence'] for row in new_reports] == ['2', '3', '4']
assert {row['streamId'] for row in new_reports} == {'NS-NEW-001'}
assert new_reports[0]['messages'][0]['state'] == 'VENUE_ACCEPTED'
assert all('quotes' not in row for report in new_reports for row in report['messages'])
assert [q['quoteState'] for q in new_reports[0]['quotes']] == ['ACTIVE', 'ACTIVE']
for report, state in zip(new_reports[1:], ('REFER_PENDING', 'REFERRED')):
    assert report['messages'] == [] and len(report['quotes']) == 1
    quote = report['quotes'][0]
    assert quote['quotaId'] == 'SQ-101' and quote['messageId'] == 'SM-NEW-001'
    assert quote['quoteState'] == state and 'referError' in quote
    assert report['views'][0]['ids'] == ['SQ-101', 'SQ-102']
    assert report['views'][0]['upsertIds'] == ['SQ-101']

requests = {row['requestId']: row for row in samples if 'requestId' in row and 'Code' not in row}
for number in range(1, 4):
    assert set(requests[f'SEND-00{number}']) == {'requestId', 'messages'}
response = next(row for row in samples if row.get('requestId') == 'SEND-001' and 'Code' in row)
assert set(response['Data']['messages'][0]) == {'messageId', 'state', 'revision'}
group = next(row['Data']['messages'][0] for row in samples if row.get('requestId') == 'GET-Q-001' and 'Code' in row)
assert group['text'] == requests['SEND-QUOTE-001']['messages'][0]['text']
assert [row['price'] for row in group['quotes']] == ['2.90', '1.80']
assert {row['quotaId'] for row in group['quotes']} == {'SQ-101', 'SQ-102'}
assert requests['REF-ONE-001']['targets'][0]['quotaIds'] == ['SQ-101']
assert set(requests['REF-GROUP-001']['targets'][0]) == {'messageId'}
# 列表示例的统计口径、两页片段及后续推送必须前后对应，不能只校验JSON语法。
replies = {row['requestId']: row for row in samples if 'requestId' in row and 'Data' in row}
assert requests['GET-Q-001']['messageId'] == group['messageId']
parent_list = replies['LIST-001']['Data']
assert parent_list['totalCount'] == 1 and parent_list['messages'][0]['quotes'] == []
opened = replies['STREAM-001']['Data']
first_page = replies['VIEW-001']['Data']
second_page = replies['PAGE-002']['Data']
assert first_page['streamId'] == second_page['streamId'] == opened['streamId']
assert opened['pushTopic'] == 'ficc.negotiation.report.' + opened['streamId']
assert first_page['sequence'] == second_page['sequence'] == '0'
assert first_page['view']['ids'] == ['SQ-101']
assert second_page['view']['ids'] == ['SQ-102']
assert second_page['view']['removeIds'] == ['SQ-101']
for data in (first_page, second_page):
    assert data['view']['totalCount'] == len(group['quotes'])
    assert data['view']['ids'] == [quote['quotaId'] for message in data['messages'] for quote in message['quotes']]
    assert len(data['view']['ids']) == data['view']['pageSize'] == 1
updates = [row for row in samples if row.get('kind') == 'UPDATE']
changed = next(row for row in updates if row['streamId'] == opened['streamId'])
assert changed['sequence'] == '1' and 'Data' not in changed and 'requestId' not in changed
assert changed['views'][0]['ids'] == second_page['view']['ids']
assert changed['messages'][0]['revision'] == '5'
assert changed['messages'][0]['quotes'][0]['referState'] == 'PENDING'
assert changed['messages'][0]['quotes'][0]['quoteState'] == 'REFER_PENDING'
assert all(q['quoteState'] == 'ACTIVE' for q in group['quotes'])
assert [r['quoteState'] for r in replies['REF-GROUP-001']['Data']['results']] == ['REFERRED', 'REFER_PENDING']
assert requests['STREAM-CLOSE-001']['streamId'] == opened['streamId']
assert replies['STREAM-CLOSE-001']['Data'] == replies['VIEW-CLOSE-001']['Data'] == {}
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
for name in ('architecture', 'policy-collaboration', 'send-state', 'quote-state', 'parse-flow', 'refer-flow', 'refer-state', 'er-business', 'er-venue', 'er-policy'):
    ET.parse(assets / (name + '.svg'))
    assert (assets / (name + '.png')).exists()
anchors = set(re.findall(r'id="([^"]+)"', html))
assert all(value in anchors for value in re.findall(r'href="#([^"]+)"', html))
assert len(re.findall(r'<details>', html)) == 13

def ddl_statements(text):
    text = re.sub(r'^--.*$', '', text, flags=re.M)
    text = re.sub(r"COMMENT ON (?:TABLE|COLUMN).*?;", '', text, flags=re.S)
    text = re.sub(r'\b(?:BEGIN|ROLLBACK);', '', text)
    return re.sub(r'\s+', ' ', text).strip()

runtime = root / 'iteration1/cgws-ficc-saletrading-common/src/main/resources/quote-send-schema.sql'
assert ddl_statements(runtime.read_text(encoding='utf-8')) == ddl_statements((assets / 'schema-review.sql').read_text(encoding='utf-8'))
assert before == {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in before}
print(f'{len(samples)}段JSON、13表字典及DDL一致性、10图、链接与原稿哈希检查通过；未运行业务测试。')
