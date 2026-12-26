"""生成Draft02离线评审文档；只处理文档与静态图片。"""
from pathlib import Path
import importlib.util
import json
import re
import xml.etree.ElementTree as ET

ASSETS = Path(__file__).resolve().parent
DESIGN = ASSETS.parent.parent
SOURCE = DESIGN / 'FICC询价与多Venue交易-领域模型及完整设计-Draft02-20261226.md'
spec = importlib.util.spec_from_file_location('review_base', ASSETS.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ASSETS = ASSETS
base.SOURCE = SOURCE
D = base.Diagram


def architecture():
    d = D(1500, 1080, '01  服务分层与状态归属', '蓝色为QT首期设计；绿色为后续执行/成交能力。各模块以有类型的命令和事件解耦。')
    d.box(475, 110, 550, 90, '前端（同事实现）＋ GW', ['询价 / 报价 / 撤改 / 历史 / 订阅；显示不同层次的结果'])
    d.rect(355, 280, 790, 360, '#eaf1fd')
    d.text(380, 295, 'QuoteSvr：按领域拆分，不引入全局业务锁', 23, True)
    d.box(405, 345, 690, 100, 'EMS 协商域 · 按Negotiation有序', ['Inquiry → Negotiation → QuoteSet → NegotiatedQuote', '命令 / 条款版本 / 业务状态 / 来源关系'])
    d.box(395, 500, 215, 105, 'OMS', ['既有报价和可用量', '按券拥有数量'], title_size=21)
    d.box(640, 500, 215, 105, 'PMS', ['行情簿', '行情变化'], title_size=21)
    d.box(885, 500, 215, 105, 'VMS', ['用户视图及补消息', '按View并行'], title_size=21)
    d.box(25, 310, 285, 165, '参考数据内存快照', ['CRM / STC用户', 'QT账号 / 权限 / 能力档案', '后台刷新，不同步回源'], title_size=19)
    d.box(1190, 310, 285, 165, 'EMS执行 → FiccPTSvr', ['订单 / 执行回报 → 成交', 'OMS唯一处理共享数量', 'PT负责确认和交易后'], base.GREEN, dashed=True, title_size=19)
    d.box(355, 750, 480, 120, 'QtIntakeSvr · QT Venue适配', ['消息 / 尝试 / 回执 / 外部引用', 'U41编码、U29关联、会话限速'])
    d.box(955, 750, 480, 120, '未来Venue适配（如IDEAL）', ['相同领域合同，不同协议能力', '独立连接、错误、回执及恢复'], base.GREEN, dashed=True)
    d.box(25, 750, 280, 120, '各服务自己的存储', ['后台提交 / 历史 / 恢复', '正常事件从内存发布'], title_size=18)
    d.box(355, 950, 480, 75, 'QT 点对点交易网络', ['当前下行Parser与人工确认规则保留'])
    d.arrow([(750,200),(750,280)], '命令 / 查询', (770,230))
    d.arrow([(1100,550),(1160,550),(1160,155),(1025,155)], '状态推送', (1175,220))
    d.arrow([(310,395),(405,395)])
    d.arrow([(1095,395),(1190,395)], dashed=True, color=base.GREEN)
    d.arrow([(610,552),(640,552)])
    d.arrow([(855,552),(885,552)])
    d.arrow([(580,445),(580,480),(990,480),(990,500)], '领域事件 → 用户投影', (650,450))
    d.arrow([(550,640),(550,750)], 'VenueCommand', (380,682))
    d.arrow([(720,750),(720,640)], 'VenueReport', (735,682))
    d.arrow([(1030,640),(1030,700),(1195,700),(1195,750)], dashed=True, color=base.GREEN)
    d.arrow([(355,585),(165,585),(165,750)], '异步持久化', (45,650))
    d.arrow([(355,815),(305,815)])
    d.arrow([(520,870),(520,950)], '发送', (455,900))
    d.arrow([(690,950),(690,870)], '回执 / 下行', (707,900))
    d.save('architecture')


def domain():
    d = D(1500, 1080, '02  领域对象、外部消息与来源', '业务对象有稳定ID；命令描述动作；传输记录描述如何送达。关联箭头不等于跨服务数据库外键。')
    d.box(60, 130, 370, 95, 'Inquiry · 询价需求', ['rfq_inquiries；可与多位对手协商'])
    d.box(565, 130, 410, 95, 'Negotiation · 双边协商', ['rfq_negotiations；固定Venue和双方'])
    d.box(565, 335, 410, 105, 'QuoteSet · 一段报价原文', ['rfq_quote_sets；同一对手、文本版本', '不是原子成交篮子'])
    d.box(565, 545, 410, 125, 'NegotiatedQuote · 一券一方向', ['rfq_quotes + rfq_quote_versions', '稳定身份＋不可变条款版本', '无结构文本允许零项，不伪造条款'])
    d.box(60, 335, 370, 105, 'Command / DomainEvent', ['rfq_commands / rfq_events', '请求幂等、因果、状态变化'])
    d.box(60, 545, 370, 125, 'SourceReference · 来源证据', ['rfq_source_links / external_refs', '原quoteId＋revision / sourceMessageId', '原始接收记录；不继承撤销权'])
    d.box(1100, 335, 350, 105, 'VenueMessage · 协议消息', ['venue_messages', '固定编码内容、能力版本和目标'])
    d.box(1100, 545, 350, 125, 'Attempt / Receipt', ['venue_send_attempts / receipts', '每次发送和每份回执独立留痕', 'QT受理不等于交易生效'])
    d.box(60, 825, 370, 115, 'Order · 执行意图（P2）', ['execution_orders / order_requests', '点价、撤单、改单'], base.GREEN, dashed=True)
    d.box(565, 825, 410, 115, 'Execution · 执行事实（P2）', ['executions；成交/纠正/撤销成交', 'OMS处理数量；保留回报因果'], base.GREEN, dashed=True)
    d.box(1100, 825, 350, 115, 'Trade · 成交（P2）', ['复用FiccPTSvr及既有合同', 'PROPOSED / EXECUTED'], base.GREEN, dashed=True)
    d.arrow([(430,178),(565,178)], '1 → 0..N', (455,145))
    d.arrow([(770,225),(770,335)], '1 → 0..N', (790,270))
    d.arrow([(770,440),(770,545)], '1 → 0..N', (790,485))
    d.arrow([(565,385),(430,385)], '命令 / 事件', (445,350))
    d.arrow([(975,385),(1100,385)], '0..N消息', (994,350))
    d.arrow([(1275,440),(1275,545)], '1 → 0..N', (1295,485))
    d.arrow([(565,600),(430,600)], '来源关联', (452,565))
    d.arrow([(660,670),(660,745),(245,745),(245,825)], '引用报价及条款版本，点价不是成交', (330,705), True, base.GREEN)
    d.arrow([(430,880),(565,880)], '执行回报', (450,848), True, base.GREEN)
    d.arrow([(975,880),(1100,880)], '既有PT合同', (986,848), True, base.GREEN)
    d.text(55, 1000, '例：一段原文有3只券 → 1个QuoteSet、最多3个已识别报价项；消息条数由Venue编码决定。', 20)
    d.save('domain')


def state():
    d = D(1500, 1040, '03  状态机：三种结果必须分开', '发送成功、QT受理和交易状态分别保存；不允许仅凭U29把报价标为已生效、已撤销或已成交。')
    d.text(40, 120, 'A. 传输状态（消息）', 23, True)
    boxes = [(40, 'PREPARED', '未发送'), (400, 'SEND_STARTED', '已记录发送意图'), (760, 'SENT', '本地发送完成'), (1120, 'ACKNOWLEDGED', 'QT受理回执')]
    for x, title, detail in boxes:
        d.box(x, 175, 320, 85, title, [detail], title_size=19)
    for x in [360,720,1080]:
        d.arrow([(x,217),(x+40,217)])
    d.box(585, 325, 380, 90, 'UNKNOWN / REJECTED / PARTIAL', ['超时、拒绝、部分受理分别处理'], title_size=18)
    d.arrow([(920,260),(920,295),(775,295),(775,325)], '超时或失败', (970,282))
    d.text(40, 475, 'B. 报价业务状态＋待处理命令', 23, True)
    d.box(40, 530, 350, 110, 'OPEN + UNVERIFIED', ['本地已记录，外部效果未证实', 'U29成功仍可保持此状态'])
    d.box(555, 530, 390, 110, 'ACTIVE + pendingCommandId', ['原条款继续有效；撤改在途', '新条款作为PROPOSED版本'])
    d.box(1110, 530, 350, 110, 'ACTIVE新版本 / CANCELED', ['精确关联的业务证据才推进', '拒绝则清待决，保留原条款'], title_size=18)
    d.arrow([(390,585),(555,585)], '业务确认', (410,550))
    d.arrow([(945,585),(1110,585)], '接受撤改', (968,550))
    d.text(48, 680, '未知结果：不猜成功、不按新请求自动重发；迟到回执按原命令和版本关联。', 20, color=base.MUTED)
    d.text(40, 760, 'C. 订单执行示例（P2）', 23, True)
    d.box(40, 815, 350, 110, '订单量1000，已成400', ['cumQty=400，leavesQty=600'], base.GREEN)
    d.box(555, 815, 390, 110, '撤单在途又成交200', ['先记录成交：cumQty=600', '不能把在途撤单当已撤'], base.GREEN)
    d.box(1110, 815, 350, 110, '剩余400被撤销', ['CANCELED，cumQty=600', 'leavesQty=0'], base.GREEN)
    d.arrow([(390,870),(555,870)], color=base.GREEN)
    d.arrow([(945,870),(1110,870)], color=base.GREEN)
    d.text(40, 980, 'Quote、Order、Execution、Trade分开建模；成交提议与外部已成交沿用现有PT区分。', 20)
    d.save('state')


def sequence():
    d = D(1500, 1220, '04  新接口发送、回执及恢复时序', '建议D4：异步持久化完成后返回受理；业务线程不等待I/O。原有报价接口语义不变。')
    actors = [(130,'前端 / GW'), (435,'EMS对象队列'), (750,'后台持久化'), (1060,'QT适配器'), (1380,'QT网络')]
    for x, label in actors:
        d.box(x-112, 115, 224, 60, label, title_size=19)
        d.parts.append(f'<line x1="{x}" y1="175" x2="{x}" y2="1110" stroke="#a1b2c5" stroke-dasharray="6 6"/>')
        for y in range(175,1110,12):
            d.draw.line((x,y,x,y+6), fill='#a1b2c5', width=1)
    steps = [
        (130,435,230,'1. quote.send：requestId、目标、原文、来源'),
        (435,750,310,'2. 提交对象＋命令＋outbox（后台执行）'),
        (750,435,390,'3. 提交完成事件；重新进入对象队列'),
        (435,130,470,'4. ACCEPTED_DURABLE：commandId及对象ID'),
        (435,1060,550,'5. 内存派发VenueCommand；恢复时才补读outbox'),
        (1060,1380,735,'7. U41：固定原文、目标、外部消息号'),
        (1380,1060,825,'8. U29：消息号、操作关联及目标回执'),
        (1060,435,990,'10. VenueReport：传输事实、原始证据引用'),
        (435,130,1080,'11. 更新投影并推送；业务效果仍独立判断'),
    ]
    for start,end,y,label in steps:
        d.arrow([(start,y),(end,y)], label, (min(start,end)+8,y-31))
    d.box(835, 610, 450, 85, '6. 适配器后台记录发送意图', ['PREPARED → SEND_STARTED提交后才发送'], title_size=18)
    d.box(835, 865, 450, 85, '9. 后台保存每份回执', ['关联不确定时保存证据，不猜测业务状态'], title_size=18)
    d.text(35, 1160, '断线/重启后：已证实未发送可派发；SEND_STARTED但无回执保持UNKNOWN，不能盲目重发。', 19)
    d.save('sequence')


def validate():
    text = SOURCE.read_text(encoding='utf-8')
    cases = re.findall(r'^\| (R[0-9]{2}) \|', text, re.M)
    assert cases == [f'R{x:02d}' for x in range(1, 33)]
    assert text.count('```') == 14
    columns = None
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('|'):
            columns = line.count('|') if columns is None else columns
            assert line.count('|') == columns, f'表格列数不一致：{number}'
        else:
            columns = None
    blocks = re.findall(r'```json\n(.*?)\n```', text, re.S)
    for block in blocks:
        json.loads(block)
    for name in ['architecture','domain','state','sequence']:
        ET.parse(ASSETS / (name + '.svg'))
    for target in re.findall(r'\]\(([^)]+)\)', text):
        if not target.startswith(('http:', 'https:', '#')):
            assert (SOURCE.parent / target.split('#')[0]).exists(), target
    page = SOURCE.with_suffix('.html').read_text(encoding='utf-8')
    assert page.count('<svg ') == 4
    ids = set(re.findall(r'id="([^"]+)"', page))
    for target in re.findall(r'href="#([^"]+)"',page):
        assert target in ids, target
    assert not re.search(r'<(?:script|link)[^>]+(?:src|href)="https?://',page)
    assert '\x01' not in page and '\x02' not in page
    print(f'文档检查通过：32项验收编号、表格、围栏、{len(blocks)}段JSON、4张SVG、本地链接及HTML目录；未执行业务测试。')


if __name__ == '__main__':
    architecture()
    domain()
    state()
    sequence()
    base.render_document()
    destination = SOURCE.with_suffix('.html')
    page = destination.read_text(encoding='utf-8').replace('Draft 01','Draft 02').replace('概要＋详细设计<br>','领域对象＋状态机＋接口＋数据<br>')
    destination.write_text(page,encoding='utf-8')
    validate()
