"""生成FIX/STC研究的静态图、离线阅读版及源码证据索引，不启动业务服务。"""
from pathlib import Path
import hashlib
import importlib.util
import json
import subprocess


ASSETS = Path(__file__).resolve().parent
DESIGN = ASSETS.parent.parent
ROOT = DESIGN.parent.parent
SOURCE = DESIGN / 'FIX与STC交易模型研究-领域对象与状态机-20261226.md'
SPEC = importlib.util.spec_from_file_location(
    'review_renderer', ASSETS.parent / 'venue-inquiry-draft01/build_review.py')
RENDERER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RENDERER)
RENDERER.ASSETS = ASSETS
RENDERER.SOURCE = SOURCE
Diagram = RENDERER.Diagram
BLUE = RENDERER.BLUE
GREEN = RENDERER.GREEN


def domain():
    diagram = Diagram(1460, 1000, '01  领域对象与状态所有权',
                      'FICC建议模型：业务对象贯穿生命周期；命令、回报及传输记录保留各自身份。')
    diagram.box(35, 130, 365, 120, 'SourceQuote · 现有OMS',
                ['客户报价 / quoteId / revision', '来源关联，不自动撤改原报价'])
    diagram.box(530, 130, 365, 120, 'Inquiry · 询价',
                ['请求条件 / 发起方 / 有效期', '可以多对手，不是执行订单'])
    diagram.box(1040, 130, 365, 120, 'Negotiation · 双边协商',
                ['明确参与方 / Venue / 角色', '归EMS，按协商有序'])
    diagram.arrow([(895, 190), (1040, 190)], '关联', (942, 157))
    diagram.box(530, 365, 365, 135, 'NegotiatedQuote · 协商报价',
                ['稳定ID + 条款版本 + 可执行性', '主动报价不要求先有Inquiry', '关联来源及接收方，不冒充订单'])
    diagram.arrow([(400, 190), (450, 190), (450, 430), (530, 430)],
                  '来源证据', (430, 290))
    diagram.arrow([(712, 250), (712, 365)], '回价关联', (730, 295))
    diagram.arrow([(1220, 250), (1220, 430), (895, 430)],
                  '管理轮次 / 回应', (1010, 400))
    diagram.box(35, 620, 365, 125, 'ExecutionOrder · 执行订单',
                ['OMS统一约束可用量', 'EMS管理执行状态及待决撤改'], GREEN)
    diagram.box(530, 620, 365, 125, 'Execution · 执行事实',
                ['执行身份 / 本次价量 / 修正引用', '不是每条回报都代表一笔成交'], GREEN)
    diagram.box(1040, 620, 365, 125, 'Trade · FiccPTSvr',
                ['成交单 / 确认 / 交易后处理', '不把外部已成交改成未成交'], GREEN)
    diagram.arrow([(625, 500), (625, 555), (215, 555), (215, 620)],
                  '订单型Venue：接受后发单', (250, 525), True, GREEN)
    diagram.arrow([(805, 500), (805, 620)], '协商型执行', (820, 550), True, GREEN)
    diagram.arrow([(400, 681), (530, 681)], '有效执行回报', (402, 649), color=GREEN)
    diagram.arrow([(895, 681), (1040, 681)], '可靠交接', (936, 649), color=GREEN)
    diagram.box(70, 825, 1320, 115, '横向证据：各自独立，不代替上面的对象',
                ['BusinessCommand / DomainEvent：请求、因果、版本、结果',
                 'TransportMessage / Attempt：消息、目标、发送、回执、未知；traceId只用于追踪'])
    diagram.save('domain')


def state():
    diagram = Diagram(1460, 900, '02  撤价状态示例：请求与生效分开',
                      '仅示意具备正式撤价能力的Venue；纯文本发送成功不能驱动“撤销已确认”。')
    diagram.box(50, 150, 330, 130, '有效报价 v3',
                ['有效条款不被请求覆盖', '没有待决操作'])
    diagram.box(570, 150, 330, 130, '有效报价 v3 + 撤价中',
                ['命令C1指向v3', '仍需处理执行/成交回报'])
    diagram.arrow([(380, 210), (570, 210)], 'WithdrawQuote(C1, v3)', (391, 176))
    diagram.box(1080, 150, 330, 130, '撤销已确认',
                ['原报价不可继续执行', '命令C1完成；历史保留'], GREEN)
    diagram.arrow([(900, 210), (1080, 210)], '确切业务确认', (924, 176), color=GREEN)
    diagram.box(570, 430, 330, 125, '结果未知 / 待核查',
                ['原对象与命令仍在', '不换ID盲重发，不当失败'])
    diagram.arrow([(735, 280), (735, 430)], '超时 / 断连', (754, 340))
    diagram.arrow([(900, 493), (1245, 493), (1245, 280)],
                  '查询或迟到确认：关联C1后推进', (945, 460), color=GREEN)
    diagram.arrow([(570, 485), (215, 485), (215, 280)],
                  '明确拒绝：原条款保留', (235, 452))
    diagram.arrow([(620, 150), (620, 112), (215, 112), (215, 150)],
                  '明确拒绝；不是超时推断', (260, 83))
    diagram.box(70, 650, 1320, 160, '成交是另一条事实流，不能被“正在撤价”覆盖',
                ['撤单途中：累计已成400 → 又成200 → 撤掉剩余400；最终已成600、可执行余量0。',
                 '若剩余先全部成交，再撤单被拒：保留全成事实，撤单命令记被拒。',
                 '图示报价状态；上述数量例子用于执行订单，详细规则见正文第6.3节。'], GREEN)
    diagram.save('state')


def architecture():
    diagram = Diagram(1460, 1040, '03  状态所有者、消息流与并发边界',
                      '建议模块划分，不表示本轮已实现；沿用现有QuoteSvr与二期PT边界。')
    diagram.box(385, 120, 690, 100, '前端 / GW',
                ['展示对象状态、发明确命令；已有协议不变，新功能合同另评审'])
    diagram.rect(325, 310, 830, 300, '#eaf1fd', BLUE)
    diagram.text(345, 327, 'QuoteSvr · 模块解耦，仍可单体部署', 21, True, BLUE)
    diagram.box(350, 375, 340, 120, 'EMS：询价 / 协商 / 执行',
                ['按协商或订单分片', '命令、回报、超时同入口有序'])
    diagram.box(760, 375, 365, 120, 'OMS：现有报价 / 数量',
                ['按券及共享报价资源管理', '预留/扣量返回独立结果'])
    diagram.arrow([(690, 430), (760, 430)], '协调', (701, 400))
    diagram.box(350, 530, 775, 60, '内部有类型的命令 / 事件总线；PMS、VMS消费投影', title_size=19)
    diagram.arrow([(730, 220), (730, 275), (520, 275), (520, 375)],
                  '业务请求', (533, 285))
    diagram.box(35, 375, 235, 175, '参考快照 / 后台I/O',
                ['CRM / 用户 / 基础资料', '异步持久化及恢复', '有界队列与结果通知'], title_size=18)
    diagram.arrow([(270, 450), (350, 450)])
    diagram.box(1210, 375, 220, 175, 'FiccPTSvr',
                ['成交事实 / 确认', '交易后状态', '幂等执行交接'], GREEN)
    diagram.arrow([(1155, 490), (1210, 490)], '事件', (1159, 460), color=GREEN)
    diagram.box(110, 720, 560, 125, 'QtIntakeSvr · QT适配器',
                ['接收命令、编码、异步发送、解析回执', '拥有消息尝试状态，不拥有正式成交'])
    diagram.box(790, 720, 560, 125, '未来Venue适配器',
                ['IDEAL等：按实际支持的交易流程映射', '不支持能力明确反馈，不模拟成功'], GREEN)
    diagram.arrow([(520, 610), (520, 720)], '适配命令 ↓', (365, 655))
    diagram.arrow([(600, 720), (600, 610)], '↑ 外部证据', (614, 655))
    diagram.arrow([(970, 610), (970, 720)], '独立能力配置', (995, 655), True, GREEN)
    diagram.text(80, 902, '并行：独立协商不互相等网络；共享数量只由OMS裁决；每个对象回报幂等且因果有序。', 20, True)
    diagram.text(80, 945, '最终一致不等于随意覆盖状态：确认范围、待决动作、未知结果和恢复证据都必须可查询。', 19)
    diagram.save('architecture')


def source_evidence():
    paths = [
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/rfq/RfqOrder.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/rfq/RfqFacade.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/rfq/RfqUtils.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/rfq/QuoteStatus.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/rfq/QuoteRespType.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/rfq/BaseManager.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/api/ServerApi.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/algo/VenueOrder.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/algo/OrderStatus.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/fix/MessageDictionary.java',
        'iteration1/sc-app-stc/src/main/java/sc/app/stc/utils/AsyncSeqThreadGroup.java',
        'iteration1/sc-app-stc-emssvr/src/main/java/sc/app/stc/ems/handler/ONHandler.java',
        'iteration1/sc-app-stc-emssvr/src/main/java/sc/app/stc/ems/handler/OCHandler.java',
        'iteration1/sc-app-stc-emssvr/src/main/java/sc/app/stc/ems/strategy/STPStrategy.java',
        'iteration1/sc-app-stc-emssvr/src/main/java/sc/app/stc/ems/resource/OrderResource.java',
        'iteration1/sc-app-stc-emssvr/src/main/java/sc/app/stc/ems/stream/EMSInputStream.java',
        'iteration1/cgws-ficc-saletrading-quotesvr/src/main/java/ficc/quote/RecognizeIntentionService.java',
        'iteration1/cgws-ficc-saletrading-qtintakesvr/src/main/java/ficc/qtintake/QTradePublishMessage.java',
        'iteration1/cgws-ficc-saletrading-qtintakesvr/src/main/java/ficc/qtintake/QTradeFixReceiver.java',
        'D:/workspace/greatewall/sc-app-stc-qtradesvr/sc-app-stc-qtradesvr/src/main/java/sc/app/stc/qtradesvr/handler/IntentionHandler.java',
        'D:/workspace/greatewall/sc-app-stc-qtradesvr/sc-app-stc-qtradesvr/src/main/java/sc/app/stc/qtradesvr/stream/QtradeStream.java',
        'D:/workspace/greatewall/stc/sc-app-stc-ptsvr/src/main/java/sc/app/stc/pt/stream/PTRStream.java',
    ]
    entries = []
    for source_path in paths:
        path = Path(source_path)
        if not path.is_absolute():
            path = ROOT / path
        content = path.read_bytes()
        commit = subprocess.run(['git', '-C', str(path.parent), 'rev-parse', 'HEAD'],
                                check=True, capture_output=True, text=True).stdout.strip()
        entries.append({'path': source_path, 'repositoryHead': commit,
                        'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content)})
    result = {'capturedOn': '2026-12-26', 'scope': '只读源码研究，不代表运行验证或生产版本',
              'files': entries}
    (ASSETS / 'source-evidence.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def render():
    RENDERER.render_document()
    page_path = SOURCE.with_suffix('.html')
    page = page_path.read_text(encoding='utf-8')
    page = page.replace('FICC询价与多Venue交易 · Draft 01', 'FIX与STC · 领域对象与状态机')
    page = page.replace('FICC 询价与交易', 'FIX / STC 领域研究')
    page = page.replace('概要＋详细设计<br>Draft 01 · 2026-12-26<br>评审稿，未实施',
                        '领域对象＋状态机<br>2026-12-26<br>研究校正稿，未实施')
    page_path.write_text(page, encoding='utf-8')


if __name__ == '__main__':
    domain()
    state()
    architecture()
    source_evidence()
    render()
    print('研究文档、三张静态图及源码证据清单已生成。')
