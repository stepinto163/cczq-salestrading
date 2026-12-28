"""生成现有精简版跨子系统时序图；橙色虚线表示待开发协作。"""
from pathlib import Path
import importlib.util

assets = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('review_base', assets.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ASSETS = assets

d = base.Diagram(1860, 1510, '上行报价跨子系统协作 · CRMSvr ≠ 外部CRM系统',
                 '实线：已有后端能力；橙色虚线：待开发。外部CRM经HTTP接入层访问CRMSvr，细节见专图；发送不等待同步。')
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
exchange(4, 3, 435, '① HTTP目录查询/全量', True)
exchange(3, 4, 495, 'NickID / QT号 / 名称', True)
d.text(xs[4], 550, 'CRM确认、修改或解除关联', 17, color='#b45a15', center=True)
exchange(4, 3, 605, '② HTTP增量/全量回传', True)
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
      ['CRM系统走HTTP，不直接写数据库/调用DPS', 'HTTP接入/ID口径及新增关联接口待联调'], title_size=19)
d.save('subsystem-collaboration')

d = base.Diagram(1560, 1050, 'CRM关联全量与增量并行 · 待开发设计',
                 '外部CRM经HTTP上传一致快照及已提交边界W，内部由CRMSvr合并；QuoteSvr发送不进入同步队列。')
d.box(40, 135, 430, 120, '外部CRM：冻结全量快照',
      ['全部有效关联＋snapshotVersion=W', '同一来源系统 / 环境 / Venue'])
d.box(565, 135, 430, 120, 'FICC CRMSvr：后台暂存',
      ['BEGIN → PAGE（幂等接收）', '收齐之前不替换有效关联'])
d.arrow([(470, 195), (565, 195)], '全量页', (480, 160))
d.box(1090, 135, 430, 120, '完整性核对',
      ['页连续、行数、唯一ID、摘要与版本', '不完整 / 冲突：不得执行缺失解除'])
d.arrow([(995, 195), (1090, 195)], 'COMMIT', (1000, 160))
d.box(40, 390, 430, 120, 'CRM期间继续发送增量',
      ['save：完整关联＋revision', '快照后提交使用sourceVersion>W'])
d.box(565, 390, 430, 120, '当前关联持久状态',
      ['增量正常落库、刷新可见', '较新解除、新增、修改都要保留'])
d.arrow([(470, 450), (565, 450)], '增量', (490, 415))
d.box(1090, 390, 430, 120, '版本合并：最后重新校验',
      ['sourceVersion>W：保留当前值', '全量缺席且旧版本≤W：解除'])
d.arrow([(1305, 255), (1305, 390)], '完整后合并', (1320, 300))
d.arrow([(995, 450), (1090, 450)], '当前值', (1005, 415))
d.box(1090, 660, 430, 120, '原子持久提交',
      ['合并关联＋解除凭据＋全量水位W', 'GET返回COMPLETED；失败不半份生效'])
d.arrow([(1305, 510), (1305, 660)], '限定目录范围的后台提交顺序', (1000, 570))
d.box(565, 660, 430, 120, '后台发布完整内存快照',
      ['失败保留最后成功快照并告警', '前端 / QuoteSvr只读，不等待外部CRM'])
d.arrow([(1090, 720), (995, 720)], '刷新', (1010, 685))
d.box(40, 660, 430, 120, '迟到旧增量：不能复活',
      ['sourceVersion≤appliedFullVersion', '返回STALE；新确认须使用新源版本'])
d.arrow([(565, 720), (470, 720)], '水位约束', (475, 685))
d.box(40, 890, 1480, 110, '首次初始化 / 每日低峰对账 / 人工补同步复用同一流程',
      ['缺页、中断、过期不会解除关联；空全量须显式确认。普通重启从本地持久数据恢复，不依赖外部系统在线。',
       '全量缺席解除只作用于该权威来源范围；QT目录缺席不能代替CRM业务解除，历史来源不明的数据先核对。'])
d.save('crm-sync-flow')

d = base.Diagram(1580, 1050, '外部CRM与FICC · 专用HTTP交互图（待开发）',
                 '外部系统只使用HTTPS / JSON；HTTP适配层内部交给CRMSvr。前端内部GW/DPS调用保持不变。')
d.rect(470, 115, 1070, 645, '#eef7f3', '#8ab5a9')
d.text(490, 125, 'FICC内部边界', 20, True)
d.box(30, 195, 340, 200, '外部CRM系统',
      ['查询 / 全量获取QT目录', '人工＋辅助确认CRM账号关联', '回传增量 / 全量 / 定期对账', '轮询批次结果；不接入GW/DPS'], title_size=22)
d.box(505, 195, 420, 200, 'HTTP接入适配层',
      ['系统身份 → 认证来源与环境', '固定HTTP路由 → 内部业务调用', 'JSON与响应状态转换', '不自行匹配或写关联业务表'], title_size=22)
d.box(1060, 195, 440, 200, 'FICC CRMSvr',
      ['读取目录 / 关联内存快照', '关联版本、幂等与全量合并', '后台持久提交后确认', 'HTTP断开不等于内部操作失败'], title_size=22)
d.arrow([(370, 255), (505, 255)], 'HTTPS请求', (380, 220))
d.arrow([(505, 345), (370, 345)], 'JSON响应', (385, 310))
d.arrow([(925, 255), (1060, 255)], '内部调用', (950, 220))
d.arrow([(1060, 345), (925, 345)], '业务结果', (950, 310))
d.box(1060, 580, 440, 135, 'FICC持久数据',
      ['QT成员目录 / CRM确认关联', '全量批次 / 源版本 / 解除凭据', '后台刷新完整内存快照'], title_size=21)
d.arrow([(1180, 580), (1180, 395)], '后台读取', (1070, 475))
d.arrow([(1390, 395), (1390, 580)], '异步提交', (1400, 475))
d.box(505, 580, 420, 135, 'QtIntakeSvr',
      ['后台查询QT机构与成员', '维护QT目录，不替CRM确认关联', '目录查询不临时同步回源QT'], title_size=21)
d.box(30, 580, 340, 135, 'QT网络',
      ['机构 / 成员查询接口', 'QT接入及凭据由FICC维护'], title_size=21)
d.arrow([(505, 620), (370, 620)], '成员查询', (395, 585))
d.arrow([(370, 690), (505, 690)], 'QT目录', (400, 655))
d.arrow([(925, 645), (1060, 645)], '后台更新', (945, 610))
d.box(30, 805, 735, 175, '数据方向一：FICC提供QT目录',
      ['CRM → HTTP query / resolve：检索人员、身份互查',
       'CRM → HTTP snapshot：OPEN → QUERY各页 → CLOSE',
       '数据在响应中返回；不需要FICC反向调用CRM接口',
       '普通查询已有内部能力；所有对外HTTP入口仍待开发'], title_size=21)
d.box(805, 805, 735, 175, '数据方向二：CRM回传确认关联',
      ['CRM → HTTP save：确认 / 修改 / 解除（含版本）',
       'CRM → HTTP sync：BEGIN → PAGE → COMMIT → GET',
       '全量合并中HTTP 202；查询COMPLETED才是已持久完成',
       '继承全量期间保留较新增量、缺失解除及防迟到规则'], title_size=21)
d.save('crm-http-interaction')
