"""生成现有精简版跨子系统时序图；橙色虚线表示待开发协作。"""
from pathlib import Path
import importlib.util

assets = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('review_base', assets.parent / 'venue-inquiry-draft01/build_review.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ASSETS = assets

d = base.Diagram(1860, 1510, '上行报价跨子系统协作 · CRMSvr ≠ 外部CRM系统',
                 '实线：已有后端能力；橙色虚线：待开发。CRM提供HTTP服务，CRMSvr主动拉取与上报；上线前目录文件铺底；发送不等待同步。')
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
exchange(5, 4, 435, '① 上线前目录文件导入', True)
exchange(3, 4, 495, '② HTTP全量/时间增量', True)
exchange(4, 3, 555, '关联快照及截止时间', True)
exchange(3, 4, 615, '③ 异步POST未命中', True)
exchange(4, 3, 675, '线索已接收，待CRM处理', True)
exchange(0, 1, 735, '③ 获取推荐', True)
exchange(1, 0, 795, '推荐收件人QT地址＋证据类型/ID', True)
exchange(0, 2, 855, '④ 仅地址缺失且来源QUOTE：quote.get兜底')
exchange(0, 3, 915, '或：按CRM ID查关联 / 检索QT目录选收件人')
exchange(0, 2, 985, '⑤ send / sendQuote：确认正文＋明确地址')
exchange(2, 5, 1045, '持久受理 → 异步发送任务')
exchange(5, 6, 1105, '排队 / 流控 / QT发送')
exchange(6, 5, 1165, 'ACK / 错误')
exchange(5, 2, 1225, '执行结果 → 保存Message / Quote状态')
exchange(2, 0, 1285, '⑥ 同一stream：messages / quotes增量')
d.box(40, 1360, 560, 110, 'QT目录与CRM关联分属不同责任',
      ['QtIntake写QT目录；外部CRM确认关系', 'CRMSvr后台拉取、落库并刷新关联快照'], title_size=19)
d.box(650, 1360, 560, 110, 'QuoteSvr持久化与Parser',
      ['消息/报价/操作/回执按原模型保存', 'send异步解析展示要素；解析失败不取消发送'], title_size=19)
d.box(1260, 1360, 560, 110, '独立系统及接入边界',
      ['CRM是HTTP服务端，CRMSvr是HTTP客户端', '首次/日终全量，交易中时间增量与未命中上报'], title_size=19)
d.save('subsystem-collaboration')

d = base.Diagram(1560, 1000, 'CRM关联同步 · 首次/日终全量＋交易中时间增量（待开发）',
                 'CRMSvr主动HTTP查询CRM。时间戳来自CRM；逐关联revision消除重复，业务查询只读本地快照。')
d.box(40, 140, 430, 145, '外部CRM HTTP服务端',
      ['全量：固定snapshotId＋asOfTime', '差分：[fromTime,toTime]含REVOKED', '提供稳定分页和可关闭的提交时间边界'])
d.box(565, 140, 430, 145, 'CRMSvr后台HTTP客户端',
      ['首次上线 / 交易后：拉取全量', '交易中：定时拉差分', '每页来自同一窗口，不取本机时间'])
d.arrow([(565, 190), (470, 190)], '查询', (490, 155))
d.arrow([(470, 255), (565, 255)], '数据', (490, 220))
d.box(1090, 140, 430, 145, '分页完整性与版本核对',
      ['收齐各页 / 唯一ID / 总数一致', '同时间多条都处理；同版本去重', '失败保留当前数据，不推进检查点'])
d.arrow([(995, 215), (1090, 215)], '后台核对', (1000, 180))
d.box(1090, 440, 430, 145, '全量与期间增量合并',
      ['updatedAt晚于全量T：保留', '全量缺席且旧变化≤T：解除', '晚到旧增量不能复活已解除项'])
d.arrow([(1305, 285), (1305, 440)], '完整后才合并', (1320, 350))
d.box(565, 440, 430, 145, '同一次后台持久提交',
      ['关联 / 解除依据 / 同步检查点', '全部成功后推进lastSyncTime', '重启从本地恢复，不依赖CRM在线'])
d.arrow([(1090, 510), (995, 510)], '落库', (1010, 475))
d.box(40, 440, 430, 145, '完整内存快照',
      ['后台发布，查询不等HTTP', 'CRM故障保留旧值并标STALE', '关联变化不重放此前报价'])
d.arrow([(565, 510), (470, 510)], '发布', (490, 475))
d.box(40, 760, 1480, 160, '不把普通更新时间扫描当成无漏同步保证',
      ['CRM必须返回包含已提交变化的稳定窗口；同时间采用闭区间重复读取和逐关联版本去重。',
       '仅有普通updated_at时：约定重叠窗口＋日终全量兜底，日内遗漏风险/延迟需双方确认。',
       '断线超过解除记录保留范围须重新全量；不允许用空增量成功掩盖历史已过期。'])
d.save('crm-sync-flow')

d = base.Diagram(1580, 1030, 'FICC主动访问外部CRM · 专用交互图（待开发）',
                 '外部CRM提供HTTP服务；FICC CRMSvr是HTTP客户端。QT目录上线前文件铺底，运行时不开放FICC回调口。')
d.rect(25, 120, 990, 650, '#eef7f3', '#8ab5a9')
d.text(45, 135, 'FICC内部', 20, True)
d.box(45, 195, 340, 220, 'QuoteSvr / 本地业务',
      ['只读本地CRM关联快照', '关联未命中产生异步线索', '不等待外部CRM或HTTP', '已有NickID可直接回价'], title_size=21)
d.box(535, 195, 440, 220, 'FICC CRMSvr · HTTP客户端',
      ['首次 / 日终全量拉取', '交易中按时间戳拉增量', '合并未命中并异步POST', '后台持久化、版本与检查点'], title_size=21)
d.box(1120, 195, 415, 220, '外部CRM · HTTP服务端',
      ['机构 / 联系人 / QT账号关联', '人工＋辅助维护关联', 'GET full / changes', 'POST unmatched接收线索'], title_size=21)
d.arrow([(385, 290), (535, 290)], '异步未命中', (395, 255))
d.arrow([(975, 260), (1120, 260)], 'HTTP请求', (995, 225))
d.arrow([(1120, 350), (975, 350)], 'JSON响应', (995, 315))
d.box(535, 560, 440, 145, 'FICC本地持久数据与快照',
      ['关联 / 解除记录 / 同步检查点', '有界未命中上报任务', '确认落库后更新完整内存快照'])
d.arrow([(755, 415), (755, 560)], '后台提交和刷新', (770, 475))
d.box(45, 560, 340, 145, 'QT机构与成员目录',
      ['QtIntake后台下载维护', '信用代码 / 名称 / NickID / QT号', '不混用QA与生产'])
d.box(1120, 560, 415, 145, '上线前铺底文件',
      ['FICC导出最新QT机构账号', 'CRM全量导入并核对数量/环境', '不作为实时发送接口'])
d.arrow([(215, 705), (215, 795), (1325, 795), (1325, 705)],
        '上线前CSV等文件交接', (600, 800), dashed=True, color='#b45a15')
d.arrow([(1325, 560), (1325, 415)], '导入CRM', (1340, 475))
d.box(45, 880, 1490, 100, '处理闭环',
      ['本地未命中 → 异步POST线索 → CRM关联维护 → CRMSvr下一轮时间增量 → 本地持久化/快照 → 后续业务使用',
       'RECEIVED只表示线索已接收，不表示匹配已完成；HTTP失败重试原reportId，不重发原报价。'], title_size=20)
d.save('crm-http-interaction')

d = base.Diagram(1510, 1030, '推荐与行情 → 直接使用QT地址 → 发送',
                 '当前推荐读库；橙色表示推荐方待补充的新数据。quote.get仅缺失兜底，不是正常发送必经步骤。')
d.box(40, 110, 410, 140, '当前推荐数据来源', ['日聚合 / 历史成交与报价', '推荐快照 / v4结果', '不是在线订阅QuoteSvr全量报价'])
d.box(550, 110, 410, 140, '推荐服务（QA负责）', ['新构建结果携带对应收件人recipient', 'QUOTE / TRADE明确区分', '历史记录允许地址缺失'])
d.box(1060, 110, 410, 140, '行情 / 最优 / 提醒推送', ['每笔报价携带自己的QT NickID', '与券/方向/来源quoteId一起入缓存', '沿用机构与交易员显示权限'])
d.arrow([(450, 180), (550, 180)], '读库', (475, 150))
d.box(550, 365, 410, 150, '客户端缓存与发送入口', ['推荐按钮或行情QT图标', '已有地址：直接生成可编辑草稿', '不逐行查询，不先查CRM'])
d.arrow([(755, 250), (755, 365)], '查询/推送', (770, 300), dashed=True, color='#b45a15')
d.arrow([(1265, 250), (1265, 440), (960, 440)])
d.box(40, 585, 410, 165, '只有地址未命中才走兜底', ['明确QUOTE来源 → quote.get', '同弹窗同ID合并补查', 'TRADE或未知ID：不当成报价查询', '仍无地址：人工从QT目录选择'])
d.arrow([(550, 440), (245, 440), (245, 585)], '缺地址', (310, 410))
d.box(550, 650, 410, 120, '用户确认 → 统一send', ['正文原样发送，明确recipient', 'sourceQuoteIds只作来源关联'])
d.arrow([(755, 515), (755, 650)], '地址已有', (770, 570))
d.arrow([(450, 700), (550, 700)])
d.box(1060, 650, 410, 120, 'QuoteSvr → QtIntake → QT', ['持久受理 / 异步发送 / ACK', 'Message与Quote独立版本回报'])
d.arrow([(960, 710), (1060, 710)])
d.box(40, 855, 1430, 110, '身份不能串用', ['一条推荐必须使用该推荐对手的地址；同机构其他联系人、成交证据里的trade_id不能代替。',
       '外部CRM关联同步本轮仅留接口边界；已知QT地址发送不等待CRM。'])
d.save('recommendation-send-flow')
