"""生成离线评审页面和三张静态架构图；不访问网络或业务环境。"""
from pathlib import Path
import html
import math
import re
from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent
DESIGN = ASSETS.parent.parent
SOURCE = DESIGN / 'FICC询价与多Venue交易-概要及详细设计-Draft01-20261226.md'
FONT = Path('C:/Windows/Fonts/msyh.ttc')
FONT_BOLD = Path('C:/Windows/Fonts/msyhbd.ttc')
INK, MUTED, BLUE, GREEN = '#172b4d', '#52647a', '#2859a6', '#187a68'


class Diagram:
    def __init__(self, width, height, title, subtitle):
        self.width, self.height = width, height
        self.parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img"><title>{html.escape(title)}</title><rect width="100%" height="100%" fill="#f7f9fc"/>']
        self.image = Image.new('RGB', (width, height), '#f7f9fc')
        self.draw = ImageDraw.Draw(self.image)
        self.text(32, 24, title, 26, True)
        self.text(32, 64, subtitle, 17, color=MUTED)

    def text(self, x, y, value, size=18, bold=False, color=INK, center=False):
        anchor = 'middle' if center else 'start'
        self.parts.append(f'<text x="{x}" y="{y + size}" text-anchor="{anchor}" font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}">{html.escape(value)}</text>')
        font = ImageFont.truetype(str(FONT_BOLD if bold else FONT), size)
        width = self.draw.textlength(value, font=font)
        self.draw.text((x - width / 2 if center else x, y), value, font=font, fill=color)

    def rect(self, x, y, w, h, fill='#ffffff', stroke='#b7c7db', dashed=False):
        dash = 'stroke-dasharray="8 5"' if dashed else ''
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2" {dash}/>')
        self.draw.rounded_rectangle((x, y, x+w, y+h), radius=12, fill=fill, outline=stroke, width=2)

    def box(self, x, y, w, h, title, lines=(), color=BLUE, fill='#ffffff', dashed=False, title_size=20):
        self.rect(x, y, w, h, fill, color, dashed)
        self.text(x+w/2, y+12, title, title_size, True, color, True)
        for index, line in enumerate(lines):
            self.text(x+w/2, y+43+index*26, line, 17, color=MUTED, center=True)

    def arrow(self, points, label=None, label_at=None, dashed=False, color=BLUE):
        point_text = ' '.join(f'{x},{y}' for x, y in points)
        dash = 'stroke-dasharray="7 5"' if dashed else ''
        self.parts.append(f'<polyline points="{point_text}" fill="none" stroke="{color}" stroke-width="2" {dash}/>')
        self.draw.line(points, fill=color, width=2)
        x1, y1 = points[-2]
        x2, y2 = points[-1]
        angle = math.atan2(y2-y1, x2-x1)
        wings = [(x2, y2), (x2-11*math.cos(angle-.4), y2-11*math.sin(angle-.4)), (x2-11*math.cos(angle+.4), y2-11*math.sin(angle+.4))]
        self.parts.append(f'<polygon points="{" ".join(f"{x},{y}" for x,y in wings)}" fill="{color}"/>')
        self.draw.polygon(wings, fill=color)
        if label:
            self.text(*label_at, label, 16, color=color)

    def save(self, name):
        (ASSETS / (name+'.svg')).write_text('\n'.join(self.parts)+ '</svg>', encoding='utf-8')
        self.image.save(ASSETS / (name+'.png'))


def architecture():
    d = Diagram(1440, 1050, '01  总体架构与职责', '第一步：QT文本询价；内部采用多Venue交易模型。蓝色为首期建议，绿色虚线为后续。')
    d.box(380, 110, 640, 88, '前端 · 同事维护', ['行情入口 / 预览确认 / 报价记录 / 状态追踪'])
    d.box(570, 248, 260, 72, '既有 GW / 登录', ['鉴权、路由、异步应答'])
    d.rect(340, 365, 720, 245, '#eaf1fd', BLUE)
    d.text(360, 380, 'QuoteSvr · 现有服务＋新增EMS模块', 20, True, BLUE)
    d.box(470, 422, 460, 85, 'EMS：指令、协商、对外报价', ['来源 / 目标 / 版本 / 业务状态'])
    d.box(365, 540, 205, 52, 'OMS：报价与量', title_size=17)
    d.box(597, 540, 195, 52, 'PMS：行情簿', title_size=17)
    d.box(820, 540, 210, 52, 'VMS：按用户视图', title_size=17)
    d.box(25, 386, 270, 160, '后台参考快照', ['CRM / STC用户 / QT目录', 'FICC Base / 异步算价', '推荐和客户意向证据'], title_size=19)
    d.box(1120, 386, 285, 145, 'FiccPTSvr · 后续', ['成交事实、确认、更正', '与OMS协调数量', 'IB适配及回执'], GREEN, dashed=True)
    d.box(460, 690, 480, 115, 'QtIntakeSvr · QT适配', ['现有FIX会话＋新增异步派发', '传输尝试 / 路由 / 回执标准化'])
    d.box(1090, 690, 315, 115, '未来Venue适配', ['IDEAL等网络', '同一业务合同、独立通道能力'], GREEN, dashed=True)
    d.box(25, 690, 310, 115, 'FICC业务数据库', ['各服务只写自身状态', '异步持久化、事件、历史查询'], title_size=19)
    d.box(460, 885, 480, 87, 'QT 外部交易网络', ['U41文本 / U29回执；后续能力逐项核实'])
    d.arrow([(700,198),(700,248)], '请求 / 订阅', (720,212))
    d.arrow([(700,320),(700,365)], '新增 execution 域', (720,331))
    d.arrow([(295,462),(470,462)], '准备结果', (305,435))
    d.arrow([(700,507),(700,528),(468,528),(468,540)])
    d.arrow([(570,566),(597,566)])
    d.arrow([(792,566),(820,566)])
    d.arrow([(930,487),(1048,487),(1048,520),(925,520),(925,540)], '指令投影', (943,492))
    d.arrow([(1030,566),(1078,566),(1078,282),(830,282)], '状态推送', (955,262))
    d.arrow([(930,458),(1120,458)], '执行回报', (977,432), True, GREEN)
    d.arrow([(650,610),(650,690)], '持久命令', (540,637))
    d.arrow([(780,690),(780,610)], '标准回执事件', (795,637))
    d.arrow([(980,610),(980,654),(1248,654),(1248,690)], '扩展适配', (1100,627), True, GREEN)
    d.arrow([(340,580),(180,580),(180,690)], '异步提交', (187,620))
    d.arrow([(460,747),(335,747)])
    d.arrow([(650,805),(650,885)], '发送', (591,838))
    d.arrow([(780,885),(780,805)], '回执 / 下行', (794,838))
    d.text(32, 1005, '业务域不直接编码FIX；适配器不拥有报价量。当前下行Parser、群路由及人工确认链路保留。', 19, color=MUTED)
    d.save('architecture')


def data_model():
    d = Diagram(1440, 900, '02  数据关系与所有权', '业务动作、逐目标结果和协议投递分层；箭头表示关联，不代表跨服务数据库外键。')
    d.text(40, 112, '来源 / 协商 / 审计', 19, True)
    d.text(545, 112, 'EMS持有的业务事实', 19, True, BLUE)
    d.text(1060, 112, '适配器传输事实', 19, True, GREEN)
    d.box(520, 170, 385, 90, 'venue_instructions', ['一次提交 / 一个动作'], title_size=21)
    d.box(520, 340, 385, 100, 'venue_instruction_targets', ['逐接收人正文 / 状态 / CRM快照'], title_size=19)
    d.box(520, 520, 385, 95, 'venue_instruction_items', ['逐券条款 / 片段 / 来源角色'], title_size=19)
    d.box(520, 700, 385, 95, 'venue_source_links', ['quoteId / sourceMessageId / receiveId'], title_size=21)
    d.box(35, 170, 355, 90, 'venue_business_events', ['业务审计 / 可靠输出事件'], title_size=19)
    d.box(35, 340, 355, 100, 'venue_negotiations', ['双边协商；群广播不伪造对手'], title_size=20)
    d.box(35, 520, 355, 95, 'venue_quotes · 后续', ['外部报价版本 / 执行关联'], GREEN, dashed=True, title_size=20)
    d.box(35, 700, 355, 95, '已有来源及原始档案', ['quotes / sources', 'qt_received_messages'], title_size=19)
    d.box(1040, 340, 365, 100, 'venue_deliveries', ['通过delivery_targets关联目标', '首期逐目标；未来允许合批'], GREEN, title_size=21)
    d.box(1040, 520, 365, 95, 'venue_delivery_attempts', ['每次尝试 / 实际FIX / 外部编号'], GREEN, title_size=19)
    d.box(1040, 700, 365, 95, 'venue_delivery_events', ['原始回执 / 标准事件 / 去重'], GREEN, title_size=20)
    d.arrow([(712,260),(712,340)], '1 : N', (730,290))
    d.arrow([(712,440),(712,520)], '1 : N', (730,466))
    d.arrow([(712,615),(712,700)], '明细或目标级来源', (730,650))
    d.arrow([(520,215),(390,215)])
    d.arrow([(520,390),(390,390)])
    d.arrow([(520,566),(390,566)], dashed=True, color=GREEN)
    d.arrow([(520,748),(390,748)])
    d.arrow([(905,390),(1040,390)], '逻辑关联', (925,359))
    d.arrow([(1222,440),(1222,520)], '1 : N', (1240,466), color=GREEN)
    d.arrow([(1222,615),(1222,700)], '回执证据', (1240,650), color=GREEN)
    d.text(32, 841, '例：2只券发给2个人 = 1条指令、2条目标、4条明细；不是4次发送。消息数不等于报价笔数。', 19, color=MUTED)
    d.save('data-model')


def sequence():
    d = Diagram(1440, 1140, '03  首期发送与状态反馈时序', '异步持久化后受理；发送、QT回执和交易生效分别记录。')
    actors = [(115, '前端 / GW'), (415, 'QuoteSvr EMS'), (700, 'EMS持久化'), (995, 'QT适配器'), (1300, 'QT网络')]
    for x, name in actors:
        d.box(x-103, 112, 206, 58, name, title_size=18)
        d.parts.append(f'<line x1="{x}" y1="170" x2="{x}" y2="1030" stroke="#a1b2c5" stroke-dasharray="6 6"/>')
        for y in range(170, 1030, 12):
            d.draw.line((x,y,x,y+6), fill='#a1b2c5', width=1)
    steps = [
        (115,415,215,'1. preview：来源、目标、正文'),
        (415,115,280,'2. 冻结预览＋能力/效果'),
        (115,415,345,'3. submit：预览＋幂等键'),
        (415,700,410,'4. 后台提交指令＋待派发事件'),
        (700,415,475,'5. 提交完成事件'),
        (415,115,540,'6. ACCEPTED（不等QT）'),
        (415,995,605,'7. 同deliveryId可靠派发'),
        (995,1300,755,'9. U41：固定原文与目标'),
        (1300,995,825,'10. U29：逐目标受理结果'),
        (995,415,915,'11. 回执持久化后通知EMS'),
        (415,115,995,'12. 更新投影并推送客户端'),
    ]
    for start,end,y,label in steps:
        d.arrow([(start,y),(end,y)], label, (min(start,end)+12,y-30))
    d.rect(838,650,390,70,'#e8f4ef',GREEN)
    d.text(855,660,'8. 适配器异步保存投递/尝试',17,True,GREEN)
    d.text(855,687,'限流后发送；不占用EMS线程',17,color=GREEN)
    d.text(34,1060,'超时：UNKNOWN → 查询/核查原投递，不创建新发送。U29成功 ≠ 客户已读 ≠ 撤价生效 ≠ 成交。',19,color=INK)
    d.save('send-sequence')


def render_inline(text):
    tokens = []
    def keep(value):
        tokens.append(value)
        return f'\x01{len(tokens)-1}\x02'
    text = re.sub(r'`([^`]+)`', lambda m: keep('<code>'+html.escape(m[1])+'</code>'), text)
    text = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)', lambda m: keep('<figure>'+ (SOURCE.parent/m[2]).read_text(encoding='utf-8') +'<figcaption>'+html.escape(m[1])+'</figcaption></figure>'), text)
    text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', lambda m: keep('<a href="'+html.escape(m[2],quote=True)+'">'+html.escape(m[1])+'</a>'), text)
    text = html.escape(text)
    text = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)
    # 内层代码标记可能在链接之外，逐次还原即可。
    for _ in range(2):
        text = re.sub(r'\x01(\d+)\x02', lambda m: tokens[int(m[1])], text)
    return text


def render_document():
    lines = SOURCE.read_text(encoding='utf-8').splitlines()
    out, toc = [], []
    index = 0
    heading_id = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith('```'):
            language = line[3:]
            code = []
            index += 1
            while index < len(lines) and not lines[index].startswith('```'):
                code.append(lines[index])
                index += 1
            out.append('<pre data-language="'+html.escape(language)+'"><code>'+html.escape('\n'.join(code))+'</code></pre>')
        elif line.startswith('#'):
            level = len(line)-len(line.lstrip('#'))
            title = line[level:].strip()
            heading_id += 1
            anchor = 'section-'+str(heading_id)
            out.append(f'<h{level} id="{anchor}">{render_inline(title)}</h{level}>')
            if level == 2:
                toc.append(f'<a href="#{anchor}">{html.escape(title)}</a>')
        elif line.startswith('|'):
            rows = []
            while index < len(lines) and lines[index].startswith('|'):
                cells = [c.strip() for c in lines[index].strip().strip('|').split('|')]
                if not all(re.fullmatch(r'[-: ]+', c or '-') for c in cells):
                    rows.append(cells)
                index += 1
            out.append('<div class="table-scroll"><table>')
            for row_index,row in enumerate(rows):
                tag = 'th' if row_index == 0 else 'td'
                out.append('<tr>'+''.join(f'<{tag}>'+render_inline(cell)+f'</{tag}>' for cell in row)+'</tr>')
            out.append('</table></div>')
            continue
        elif re.match(r'^(\d+\. |\- )',line):
            ordered = not line.startswith('- ')
            tag = 'ol' if ordered else 'ul'
            out.append('<'+tag+'>')
            pattern = r'^\d+\. ' if ordered else r'^\- '
            while index < len(lines) and re.match(pattern,lines[index]):
                out.append('<li>'+render_inline(re.sub(pattern,'',lines[index]))+'</li>')
                index += 1
            out.append('</'+tag+'>')
            continue
        elif line.startswith('!['):
            out.append(render_inline(line))
        else:
            out.append('<p>'+render_inline(line)+'</p>')
        index += 1
    css = '''
    :root{color-scheme:light;--ink:#172b4d;--blue:#2859a6}*{box-sizing:border-box}body{margin:0;background:#edf2f7;color:var(--ink);font:16px/1.8 "Microsoft YaHei",system-ui,sans-serif}nav{position:fixed;top:0;left:0;bottom:0;width:250px;background:#162b49;color:white;padding:26px 18px;overflow:auto}nav strong{font-size:19px}nav small{display:block;color:#b8cce7;margin:10px 0 24px}nav a{display:block;color:#d5e5fb;text-decoration:none;padding:7px 8px;font-size:14px;border-radius:5px}nav a:hover{background:#2b4568}main{margin:24px 26px 24px 276px;background:white;max-width:1440px;padding:38px 44px;box-shadow:0 6px 30px #142e4b10}h1{font-size:30px;line-height:1.5}h2{font-size:25px;border-bottom:2px solid #c6d8ef;padding:25px 0 12px;scroll-margin-top:20px}h3{font-size:20px;margin-top:30px}p{margin:14px 0}a{color:var(--blue)}code{font-family:Consolas,monospace;background:#edf3fa;padding:2px 5px;border-radius:3px;font-size:.9em;overflow-wrap:anywhere}pre{background:#14263e;color:#edf5ff;padding:22px;overflow:auto;border-radius:8px;line-height:1.55;font-size:14px}pre code{background:none;padding:0;color:inherit}.table-scroll{overflow:auto;margin:20px 0}table{width:100%;border-collapse:collapse;font-size:14px}th{background:#e8f0fb;text-align:left}td,th{border:1px solid #d6e0ed;padding:10px 12px;vertical-align:top}tr:nth-child(even) td{background:#f8fafc}figure{margin:28px 0;page-break-inside:avoid}svg{width:100%;height:auto;display:block;border:1px solid #d8e2ee;border-radius:8px}figcaption{color:#52647a;font-size:13px;text-align:center;margin:8px}li{margin:7px 0}footer{margin-top:45px;border-top:1px solid #ccd6e1;padding-top:15px;color:#52647a;font-size:13px}button{margin-top:20px;border:1px solid #a8c3e6;border-radius:5px;background:transparent;color:white;padding:8px 12px;cursor:pointer}@media(max-width:1050px){nav{position:static;width:auto}nav a{display:inline-block}main{margin:12px;padding:22px}}@media print{nav{display:none}main{margin:0;padding:0;box-shadow:none;max-width:none}body{background:white;font-size:10pt}h1{font-size:22pt}h2{font-size:16pt;break-after:avoid}h3{font-size:12pt;break-after:avoid}td,th{font-size:9pt;padding:6px}pre{white-space:pre-wrap;background:#f3f6fa;color:#172b4d;font-size:9pt}tr{break-inside:avoid}a{color:inherit;text-decoration:none}.table-scroll{overflow:visible}figure{break-inside:avoid}}
    '''
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FICC询价与多Venue交易 · Draft 01</title><style>'+css+'</style><body><nav><strong>FICC 询价与交易</strong><small>概要＋详细设计<br>Draft 01 · 2026-12-26<br>评审稿，未实施</small>'+''.join(toc)+'<button onclick="window.print()">打印 / 保存为PDF</button></nav><main>'+''.join(out)+'<footer>离线评审文档 · 所有图表内嵌，无外部网络依赖。接口、表结构及参数为待评审草案。</footer></main></body></html>'
    SOURCE.with_suffix('.html').write_text(page, encoding='utf-8')


if __name__ == '__main__':
    architecture()
    data_model()
    sequence()
    render_document()
    print('Generated: 3 SVG/PNG diagrams and offline HTML review document.')
