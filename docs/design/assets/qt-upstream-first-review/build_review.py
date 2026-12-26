"""生成首期上行设计阅读版；仅文档处理。"""
from pathlib import Path
import importlib.util
import json
import re
import xml.etree.ElementTree as ET

ASSETS = Path(__file__).resolve().parent
SOURCE = ASSETS.parent.parent / 'QT上行报价询价回价-首期设计评审-20261226.md'
spec = importlib.util.spec_from_file_location('base', ASSETS.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ASSETS = ASSETS
base.SOURCE = SOURCE
d = base.Diagram(1500, 850, '首期：报价、询价、回价共用发送链路', '业务语义由EMS保存；QT适配器只处理传输。回价关联原来价，但不自动确认报价或成交。')
d.box(40, 150, 370, 110, '前端 ＋ GW', ['选对手、编辑原文、确认发送', '查询状态、历史及来源链'])
d.box(560, 150, 400, 110, 'QuoteSvr · EMS协商模块', ['inquiry.send / quote.send', '来源、权限、幂等、业务对象'])
d.box(1110, 150, 350, 110, 'QtIntake · QT适配器', ['冻结目标与报文、发送尝试', 'U41 TEXT / U29回执'], title_size=19)
d.arrow([(410,205),(560,205)], '业务请求', (440,165))
d.arrow([(960,205),(1110,205)], 'VenueCommand', (977,165))
d.box(1110, 435, 350, 100, 'QT网络及明确对手', ['报价 / 询问 / 回价原文'])
d.arrow([(1200,260),(1200,435)], '发送原文', (1115,337))
d.arrow([(1370,435),(1370,260)], '实际回执', (1380,337))
d.box(560, 435, 400, 100, '状态投影及用户流', ['本地受理 / 已发送 / QT受理', '拒绝 / 部分 / 未知分开显示'])
d.arrow([(1110,230),(1020,230),(1020,380),(900,380),(900,260)], 'VenueReport', (1030,335))
d.arrow([(760,260),(760,435)], '业务状态变化', (630,335))
d.arrow([(560,485),(230,485),(230,260)], '查询 / 推送 / 补消息', (280,450))
d.box(40, 660, 570, 115, '后台参考数据与持久化', ['账号 / QT目录 / CRM内存快照；请求不回源', '有界异步提交与恢复；不占业务线程等I/O'])
d.box(770, 660, 690, 115, '对手真实回复 → 现有下行链路 → 来源关联', ['原有身份、Parser、群路由和去重保持', '明确外部引用自动关联；仅文本相似则候选待确认'])
d.arrow([(670,260),(490,340),(490,610),(325,610),(325,660)])
d.arrow([(1285,535),(1285,660)])
d.text(40,805,'首期不包含：自动成交、自动配平、把文本REF当原生撤销；这些需求保留后续评审。',18)
d.save('flow')
base.render_document()
destination = SOURCE.with_suffix('.html')
page = destination.read_text(encoding='utf-8').replace('FICC询价与多Venue交易 · Draft 01','QT上行报价询价回价 · 首期评审').replace('FICC 询价与交易','QT 上行首期').replace('概要＋详细设计<br>Draft 01','报价＋询价＋回价<br>首期合同')
destination.write_text(page, encoding='utf-8')
text = SOURCE.read_text(encoding='utf-8')
blocks = re.findall(r'```json\n(.*?)\n```', text, re.S)
assert len(blocks) == 4 and text.count('```') == 8
for block in blocks:
    json.loads(block)
columns = None
for line in text.splitlines():
    if line.startswith('|'):
        columns = line.count('|') if columns is None else columns
        assert columns == line.count('|')
    else:
        columns = None
for target in re.findall(r'\]\(([^)]+)\)', text):
    if not target.startswith(('https:', 'http:', '#')):
        assert (SOURCE.parent / target.split('#')[0]).exists(), target
ET.parse(ASSETS / 'flow.svg')
assert page.count('<svg ') == 1
ids = set(re.findall(r'id="([^"]+)"', page))
assert all(x in ids for x in re.findall(r'href="#([^"]+)"', page))
print('Document checks passed: 4 JSON samples, tables, links, SVG and HTML anchors. No business tests executed.')
