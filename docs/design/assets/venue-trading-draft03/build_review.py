"""生成双边交易闭环Draft03的离线图文稿，并核对文档结构；不运行产品代码。"""
from pathlib import Path
import importlib.util
import json
import re
import xml.etree.ElementTree as ET

ASSETS = Path(__file__).resolve().parent
DESIGN = ASSETS.parent.parent
SOURCE = DESIGN / 'FICC双边交易闭环-领域状态接口与数据设计-Draft03-20261226.md'
spec = importlib.util.spec_from_file_location('review_base', ASSETS.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ASSETS = ASSETS
base.SOURCE = SOURCE
D = base.Diagram


def architecture():
    d = D(1600, 1140, '01  分层、服务职责与数据流', '首期在现有服务中增加领域模块；逻辑边界不是强制拆成多个进程。绿色虚线为未来能力。')
    d.box(450, 115, 700, 95, '前端 ＋ GW', ['明确目标和原文、提交命令；查询处理进度、回执、来源与历史'])
    d.rect(330, 300, 940, 415, '#eaf1fd')
    d.text(350, 310, 'QuoteSvr：每类状态有自己的所有者', 23, True)
    d.box(365, 365, 870, 125, 'EMS 协商域', ['DealingCase内部处理上下文；Negotiation按对手分支有序', '询价 / 来价 / 回价 / 撤改 / 来源关系 / 命令结果'])
    d.box(365, 560, 255, 110, 'OMS', ['现有报价及可用数量', '不重复创建来价'])
    d.box(680, 560, 245, 110, 'PMS', ['行情簿', '行情事件'])
    d.box(985, 560, 250, 110, 'VMS', ['按用户 / View并行', '快照＋增量＋补消息'])
    d.box(20, 365, 275, 150, '参考数据内存快照', ['CRM / STC用户 / QT身份', '权限、路由、Venue能力', '后台刷新；热路径不查库'], title_size=18)
    d.box(1305, 365, 275, 150, 'EMS执行 ＋ FiccPTSvr', ['订单 → 执行事实 → 成交', 'OMS协调可用量', '复用PT两阶段合同'], base.GREEN, dashed=True, title_size=18)
    d.box(330, 815, 535, 120, 'QtIntakeSvr · QT Venue适配', ['原始接收、身份路由、Parser、现有去重', '新上行编码、发送尝试、回执与外部引用'])
    d.box(975, 815, 540, 120, '未来Venue适配（CFETS / iDeal等）', ['相同领域合同、各自协议和能力版本', '必须核验对应产品接口，不套用QT字段'], base.GREEN, dashed=True, title_size=19)
    d.box(20, 815, 275, 120, '各服务的后台存储', ['异步提交、恢复、历史', '不让业务线程等数据库'], title_size=18)
    d.box(330, 1020, 535, 75, 'QT点对点交易网络', ['本方回显和对手来价继续区分'])
    d.arrow([(800,210),(800,300)], '命令 / 查询', (820,248))
    d.arrow([(1235,615),(1285,615),(1285,160),(1150,160)], '用户推送', (1300,245))
    d.arrow([(295,425),(365,425)])
    d.arrow([(1235,425),(1305,425)], dashed=True, color=base.GREEN)
    d.arrow([(490,560),(490,490)], '来源变更', (395,514))
    d.arrow([(620,615),(680,615)])
    d.arrow([(925,615),(985,615)])
    d.arrow([(1110,490),(1110,560)], '协商投影', (1120,515))
    d.arrow([(500,715),(500,815)], 'VenueCommand', (345,755))
    d.arrow([(730,815),(730,715)], '来源 / VenueReport', (745,755))
    d.arrow([(1130,715),(1130,815)], dashed=True, color=base.GREEN)
    d.arrow([(330,650),(155,650),(155,815)], '异步落库', (55,715))
    d.arrow([(330,875),(295,875)])
    d.arrow([(500,935),(500,1020)], '发送', (435,968))
    d.arrow([(720,1020),(720,935)], '下行 / 回执', (735,968))
    d.save('architecture')


def domain():
    d = D(1600, 1120, '02  对象关系及表归属', 'Case串起业务，但不把不同对手变成同一份报价；每条分支可独立并行，来源关联不转移交易权。')
    d.box(40, 130, 420, 105, 'QT来源证据 ＋ 现有客户报价', ['qt_received_messages / sources / quotes', 'SourceReference引用，不复制原始账本'], title_size=19)
    d.box(610, 130, 420, 105, 'DealingCase · 内部处理单', ['dealing_cases / dealing_case_sources', '不是外部订单，不强制RFQ'])
    d.box(610, 340, 420, 105, 'Negotiation · 双边分支', ['negotiations；A、B、C各有一条', '固定Venue、双方身份和发送账户'])
    d.box(40, 340, 420, 105, 'Inquiry · 可选询价请求', ['negotiation_inquiries', '同一分支可多次；主动回价可以没有'])
    d.box(610, 555, 420, 105, 'QuoteBatch · 原文及报价批次', ['negotiation_quote_batches', 'INBOUND或OUTBOUND；不承诺原子成交'])
    d.box(610, 765, 420, 120, 'NegotiatedQuote ＋ 条款版本', ['negotiation_quotes / quote_versions', '每项一券一方向；批次允许零个结构项', '本方改价：同一身份＋新条款版本'])
    d.box(1160, 340, 400, 105, 'Command / Event', ['dealing_commands / dealing_events', '动作幂等、版本、回报因果'])
    d.box(1160, 555, 400, 105, 'VenueMessage / Attempt / Receipt', ['venue_messages / send_attempts / receipts', '业务编号与QT编号分开'], title_size=18)
    d.box(40, 765, 420, 120, 'Relation · 关联证据', ['negotiation_links', '同分支REPLY_TO；跨分支DERIVED_FROM', 'EXACT / MANUAL / CANDIDATE'])
    d.box(610, 980, 950, 90, 'P2：Order → Execution → PT Trade', ['execution_orders / executions；成交登记复用FiccPTSvr；两腿不是一笔成交'], base.GREEN, dashed=True)
    d.arrow([(460,183),(610,183)], '引用来源', (490,148))
    d.arrow([(820,235),(820,340)], '1 → N', (840,277))
    d.arrow([(610,392),(460,392)], '1 → 0..N', (480,354))
    d.arrow([(820,445),(820,555)], '1 → 0..N', (840,490))
    d.arrow([(820,660),(820,765)], '1 → 0..N', (840,700))
    d.arrow([(1030,392),(1160,392)], '命令及事件', (1043,353))
    d.arrow([(1360,445),(1360,555)], '协议适配', (1380,488))
    d.arrow([(610,825),(460,825)], '来源 / 回复', (480,785))
    d.arrow([(820,885),(820,980)], '引用条款；接受≠成交', (850,923), True, base.GREEN)
    d.text(40, 960, 'Case摘要为派生投影；', 19)
    d.text(40, 993, '不参与所有分支的全局加锁。', 19)
    d.save('domain')


def lifecycle():
    d = D(1600, 1240, '03  整体业务闭环：并行、回价与收尾', '实线是业务处理路径；每笔报价、每条命令还有独立状态。可直接回价，无需强制造询价请求。')
    d.box(40, 125, 350, 100, 'QT客户A来价', ['现有下行接收与待确认', '不会自动创建新的Case'])
    d.box(530, 125, 470, 100, '人工发起处理 · Case OPEN', ['关联原quote / source / receivedMessage', '创建A分支，保留原始事实'])
    d.box(1170, 125, 390, 100, '直接回价 / 主动报价', ['没有询价也成立', '一笔本方新报价，明确目标'])
    d.arrow([(390,175),(530,175)], '用户操作', (413,140))
    d.arrow([(1000,175),(1170,175)])
    d.box(165, 350, 460, 100, 'B分支：询价 → 收到B回复', ['可靠引用可关联；否则候选后人工确认'])
    d.box(825, 350, 460, 100, 'C分支：询价 → 仍在等待', ['B已回复不代表C关闭；独立推进'])
    d.arrow([(650,225),(650,290),(395,290),(395,350)])
    d.arrow([(880,225),(880,290),(1055,290),(1055,350)])
    d.box(165, 560, 1120, 100, '向A回价：本方报价NQ-A2', ['replyTo关联A来价；derivedFrom参考B回复；B报价身份、余额和撤销权不转移'])
    d.arrow([(395,450),(395,560)], '报价参考', (415,495))
    d.arrow([(1365,225),(1365,610),(1285,610)])
    d.text(870, 495, '摘要可同时显示：已回价＋1家待回复', 18)
    d.box(40, 770, 440, 120, '本方报价更新 / 撤销', ['原版本＋pendingCommand', '确切回执 / 业务证据决定结果', '对手撤价不自动撤本方报价'])
    d.box(580, 770, 440, 120, '继续协商 / 追加询价', ['可反复往返；一对手一分支', '来源变化提示影响，用户决策', '未决状态保留，不假装闭合'])
    d.box(1120, 770, 440, 120, 'P2接受 → 执行 → 成交', ['允许先成交一腿，随后补齐', '单笔已成交 ≠ 整组已完成', '买卖量配平 / 撤余量 / 成交更正'], base.GREEN, dashed=True)
    for end in [260,800,1340]:
        d.arrow([(725,660),(725,715),(end,715),(end,770)], dashed=end==1340, color=base.GREEN if end==1340 else base.BLUE)
    d.box(40, 1025, 440, 105, 'OPEN', ['用户提出结束处理', '不等于自动撤销外部报价'])
    d.box(580, 1025, 440, 105, 'CLOSING', ['核清未决责任＋买卖成交量配平', '未配平不能结束，保留补腿入口'])
    d.box(1120, 1025, 440, 105, 'CLOSED', ['无成交结束，或配平且责任已核清', '迟到/更正引入差额时重开责任并告警'])
    d.arrow([(480,1078),(580,1078)])
    d.arrow([(1020,1078),(1120,1078)])
    d.text(45, 950, 'Case生命周期（关闭与迟到规则为待评审D2）', 22, True)
    d.text(45, 1170, '状态不是单一“已完成”：未知回执、其他等待分支、剩余数量及交易后责任都必须在摘要中看见。', 19)
    d.save('lifecycle')


def evidence():
    d = D(1600, 1070, '04  三层状态：什么证据能推进什么状态', '超时不等于失败，也不等于可以重新发一笔；回执必须按Venue、环境、账号、目标、操作和版本关联。')
    lanes = [
        (135, '命令：用户这次操作怎样了？', [('ACCEPTED','本地持久受理'),('DISPATCHING','已交协议适配'),('AWAITING_RESULT','等待对应结果'),('SUCCEEDED / REJECTED','按resultScope解释')]),
        (410, '传输：QT收到了什么？', [('PREPARED','不可变编码已准备'),('SEND_STARTED','发送意图已保存'),('SENT','本地发送完成'),('ACKNOWLEDGED','匹配的QT受理回执')]),
        (685, '报价：外部业务效果是否证实？', [('UNVERIFIED','来价/本地记录'),('ACTIVE','外部有效已证实'),('ACTIVE + pending','撤改命令在途'),('ACTIVE新版本 / CANCELED','相应业务证据已证实')]),
    ]
    for y,label,nodes in lanes:
        d.text(35,y,label,23,True)
        for i,(title,detail) in enumerate(nodes):
            x=35+i*400
            d.box(x,y+55,330,90,title,[detail],title_size=18)
            if i<3:
                d.arrow([(x+330,y+100),(x+400,y+100)])
    d.text(40, 320, '命令的成功范围可为LOCAL / TRANSPORT / BUSINESS；不能只给一个成功码掩盖差异。', 19)
    d.text(40, 595, 'U29是否确认原生撤改，须核验实际协议；文本发送ACK不自动推进报价业务状态。', 19)
    d.text(40, 880, '撤改拒绝保留原条款；超时保持未决。对手来价的撤销仍遵守现有人工确认规则。', 19)
    d.box(305, 945, 990, 80, 'UNKNOWN / PARTIAL：作为可查询、可回溯的正式状态', ['迟到结果按原命令补齐；重启后不盲目重发可能已经送达的报价'], title_size=19)
    d.save('evidence')


def sequence():
    d = D(1600, 1270, '05  回价发送与状态回传时序', 'D1建议：后台提交后返回“本地已受理”，不阻塞业务工作线程；新的异步接口不改变既有quote接口。')
    actors=[(140,'前端 / GW'),(470,'EMS分支队列'),(800,'后台持久化'),(1130,'QT适配器'),(1460,'QT网络')]
    for x,label in actors:
        d.box(x-115,120,230,60,label,title_size=19)
        d.parts.append(f'<line x1="{x}" y1="180" x2="{x}" y2="1170" stroke="#a1b2c5" stroke-dasharray="6 6"/>')
        for y in range(180,1170,12):
            d.draw.line((x,y,x,y+6),fill='#a1b2c5',width=1)
    steps=[
        (140,470,240,'1. quote.send：目标、原文、replyTo / derivedFrom'),
        (470,800,325,'2. 异步提交：对象＋命令＋领域事件/outbox'),
        (800,470,410,'3. 提交完成事件，按分支顺序回到内存处理'),
        (470,140,495,'4. ACCEPTED + commandId；本地持久受理'),
        (470,1130,580,'5. 内存派发VenueCommand；数据库仅用于故障恢复补发'),
        (1130,1460,770,'7. 纯文本U41，不附结构化报价组'),
        (1460,1130,860,'8. 匹配U29 / 后续业务证据'),
        (1130,470,1045,'10. VenueReport：实际状态＋证据引用＋因果'),
        (470,140,1140,'11. 更新本分支和相关View；Case摘要异步更新'),
    ]
    for start,end,y,label in steps:
        d.arrow([(start,y),(end,y)],label,(min(start,end)+8,y-31))
    d.box(915,630,430,90,'6. 适配器异步保存发送意图',['SEND_STARTED提交完成后执行发送'],title_size=19)
    d.box(915,900,430,90,'9. 异步保存回执并发布事实',['UNKNOWN迟到结果也必须保留'],title_size=19)
    d.text(40,1205,'本方回显不创建对手报价；真实对手回复仍走既有下行链路，再按关联证据进入对应分支。',19)
    d.save('sequence')


def validate():
    text=SOURCE.read_text(encoding='utf-8')
    cases=re.findall(r'^\| (T[0-9]{2}) \|',text,re.M)
    assert cases==[f'T{x:02d}' for x in range(1,41)], cases
    blocks=re.findall(r'```json\n(.*?)\n```',text,re.S)
    assert len(blocks)==10 and text.count('```')==20
    for block in blocks:
        json.loads(block)
    columns=None
    for number,line in enumerate(text.splitlines(),1):
        if line.startswith('|'):
            columns=line.count('|') if columns is None else columns
            assert line.count('|')==columns, f'表格列数：{number}'
        else:
            columns=None
    for name in ['architecture','domain','lifecycle','evidence','sequence']:
        ET.parse(ASSETS/(name+'.svg'))
    for target in re.findall(r'\]\(([^)]+)\)',text):
        if not target.startswith(('http:','https:','#')):
            assert (SOURCE.parent/target.split('#')[0]).exists(), target
    page=SOURCE.with_suffix('.html').read_text(encoding='utf-8')
    assert page.count('<svg ')==5
    ids=set(re.findall(r'id="([^"]+)"',page))
    for anchor in re.findall(r'href="#([^"]+)"',page):
        assert anchor in ids
    assert not re.search(r'<(?:script|link)[^>]+(?:src|href)="https?://',page)
    assert '\x01' not in page and '\x02' not in page
    print('文档检查通过：40项验收编号、10段JSON、表格、5张SVG、本地链接及HTML目录；没有执行业务测试。')


if __name__=='__main__':
    architecture()
    domain()
    lifecycle()
    evidence()
    sequence()
    base.render_document()
    destination=SOURCE.with_suffix('.html')
    page=destination.read_text(encoding='utf-8').replace('Draft 01','Draft 03').replace('FICC询价与多Venue交易 ·','FICC双边交易闭环 ·').replace('概要＋详细设计<br>','领域＋整体状态＋接口＋数据<br>')
    destination.write_text(page,encoding='utf-8')
    validate()
