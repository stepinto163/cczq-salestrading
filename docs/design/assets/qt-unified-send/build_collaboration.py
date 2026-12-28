"""生成现有精简版跨子系统时序图；橙色虚线表示待开发协作。"""
from pathlib import Path
import importlib.util

assets = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('review_base', assets.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ASSETS = assets

d = base.Diagram(1860, 1510, '上行报价跨子系统协作 · CRMSvr ≠ 外部CRM系统',
                 '实线：已有后端能力；橙色虚线：待开发或待联调。发送不等待CRM匹配；已有不等于正式前端已验收。')
actors = [
    ('FICC前端', '用户确认正文/收件人'),
    ('智能推荐', '证据类型及来源ID'),
    ('QuoteSvr', '来源报价/发送/回报'),
    ('FICC CRMSvr', '目录与关联接口'),
    ('外部CRM系统', '人工＋辅助确认关联'),
    ('QtIntakeSvr', '目录下载/QT适配'),
    ('QT网络', '成员接口/发送/ACK'),
]
xs = [145 + 260 * i for i in range(len(actors))]
for x, (title, desc) in zip(xs, actors):
    d.box(x-118, 115, 236, 85, title, [desc], title_size=20)
    d.arrow([(x, 215), (x, 1310)], dashed=True, color='#cbd5e1')

def exchange(a, b, y, label, pending=False):
    color = '#b45a15' if pending else '#2859a6'
    d.arrow([(xs[a], y), (xs[b], y)], dashed=pending, color=color)
    if pending:
        # PNG预览也保留虚线语义；通用图形工具仅在SVG中画虚线。
        left, right = sorted((xs[a], xs[b]))
        for start in range(left + 16, right - 16, 12):
            d.draw.line([(start, y), (min(start + 4, right - 16), y)], fill='#f7f9fc', width=2)
    d.text((xs[a]+xs[b])/2, y-32, label, 17, color=color, center=True)

exchange(5, 6, 255, '后台下载机构成员')
exchange(6, 5, 315, 'QT目录 → 本地目录表')
d.text(xs[3], 373, '后台读本地目录表和关联表 → 原子替换快照', 17, center=True)
exchange(4, 3, 435, '① 查询QT人员目录', True)
exchange(3, 4, 495, 'NickID / QT号 / 名称', True)
d.text(xs[4], 550, 'CRM确认、修改或解除关联', 17, color='#b45a15', center=True)
exchange(4, 3, 605, '② 回传关联＋版本', True)
exchange(3, 4, 665, '后台事务提交后应答', True)
exchange(0, 1, 735, '③ 获取推荐', True)
exchange(1, 0, 795, 'QUOTE / TRADE及真实ID', True)
exchange(0, 2, 855, '④ QUOTE：quote.get → 来源NickID')
exchange(0, 3, 915, '或：按CRM ID查关联 / 检索QT目录选收件人')
exchange(0, 2, 985, '⑤ send / sendQuote：确认正文＋明确地址')
exchange(2, 5, 1045, '持久受理 → 异步发送任务')
exchange(5, 6, 1105, '排队 / 流控 / QT发送')
exchange(6, 5, 1165, 'ACK / 错误')
exchange(5, 2, 1225, '执行结果 → 保存Message / Quote状态')
exchange(2, 0, 1285, '⑥ 同一stream：messages / quotes增量')
d.box(40, 1360, 560, 110, 'QT目录与CRM关联分属不同责任',
      ['QtIntake写QT目录；外部CRM确认关系', 'CRMSvr拟接收关联写入，后台刷新内存快照'], title_size=19)
d.box(650, 1360, 560, 110, 'QuoteSvr持久化与Parser',
      ['消息/报价/操作/回执按原模型保存', 'send异步解析展示要素；解析失败不取消发送'], title_size=19)
d.box(1260, 1360, 560, 110, '独立系统及接入边界',
      ['CRM系统不直接写FICC数据库、不持QT密钥', '接入身份/ID口径及新增关联接口待联调'], title_size=19)
d.save('subsystem-collaboration')
