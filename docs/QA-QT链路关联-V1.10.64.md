# QT → Parser → 派生报价日志关联 V1.10.64

用于输入券码、原文关键词或一个关联ID，找到原始QT、Parser结果、路由去重与Quote创建结果。前端协议、报价ID、去重规则、人工确认规则不变。

## 先看三个标识

| 字段 | 含义 |
|---|---|
| receiptId（QTR-） | 每次FIX接收一个雪花编号；Inbox保留首次接收编号，重放另记received/retained关联 |
| traceId（QTG-） | 群去重确定后，直接复用已有群事件指纹；同群事件副本共用，不新增哈希或判重规则 |
| parserResultId（QTP-） | 一份Parser解析结果的雪花编号；不同消息复用缓存/并发结果时共用，不能据此判断属于同群事件 |

接收时群关系尚未裁决，traceId暂为receiptId；FORWARD或GROUP_DEDUP将receipt关联到最终QTG trace。单聊保留接收范围trace。这个阶段变化不要求修改原始日志，通过receipt连接即可。

parserDecisionId/日志decisionId继续标识每次处理决策；clientQuoteId、requestId、最终quoteId保持原约定。首次消息可能派生多笔报价，子报价共用接收/决策关系，各有业务ID。缓存source为REMOTE/CACHE/COALESCED，容量拒绝为NOT_CALLED；决策档案重放沿用原结果，不重新调用Parser。

## 日志怎么看

- `DPS RECEIVE topic=qt.fix.S`：原始FIX及接收人、receiptId。正文仍受已有字节上限控制。
- `DPS RESULT topic=qt.parser.result`：实际调用所得规范化Parser结果、原文、parserResultId；DEBUG正文只在真实调用完成时输出一次，缓存命中不重复输出大正文，INFO仍有结果编号摘要。
- `PARSER_COMPENSATION state=DECIDED`：当前接收、保留接收、解析结果、决策、模式、回退原因及产出数。
- `PARSER_DERIVED`：决策/解析结果 → clientQuoteId、券、方向。
- `FORWARD state=SENT / DUPLICATE_SUPPRESSED`：最终trace、当前receipt、retainedReceipt、canonicalRequestId、quoteCreateCalled、quoteId、处理人姓名。这里只计实际create，不把副本当创建成功。
- `QT_INTAKE state=RECEIVED`：QuoteSvr记录trace、receipt、请求ID及归属姓名。随后移除两个诊断字段，不能进入幂等指纹或前端source。
- `INBOX ... EVENT_REPLAY/CONFLICT`：本次receipt与保留receipt；真实改价等内容冲突规则不变。

旧Inbox/旧群决策可能没有receiptId，显示null并用已有requestId/canonicalRequestId关联，不伪造历史首次接收编号。trace本身复用已有去重范围：改动时间、动作、正文等按原规则处理，不能承诺原规则无法区分的事件会被trace自动区分。

同群三人收到一笔报价的简化示意（不是生产记录）：

```text
FIX state=BUFFERED receiptId=QTR-1 requestId=QT-A
FIX state=BUFFERED receiptId=QTR-2 requestId=QT-B
FIX state=BUFFERED receiptId=QTR-3 requestId=QT-C
FORWARD state=SENT traceId=QTG-X receiptId=QTR-1 retainedReceiptId=QTR-1 quoteCreateCalled=true quoteId=Q-1
FORWARD state=DUPLICATE_SUPPRESSED traceId=QTG-X receiptId=QTR-2 retainedReceiptId=QTR-1 quoteCreateCalled=false quoteId=Q-1
FORWARD state=DUPLICATE_SUPPRESSED traceId=QTG-X receiptId=QTR-3 retainedReceiptId=QTR-1 quoteCreateCalled=false quoteId=Q-1
```

## 检索及增量Python

Python3标准库，无账号、数据库连接或C#依赖；只读完整稳定的日志副本，支持.log/.gz，不直接扫描tar包。默认两遍读取、最多50万个关联ID和300条输出；超出ID上限报错，输出截断和原正文截断会明确显示。不会把全行情快照中的多笔报价误连成一组。

```bash
python3 tools/trace_qt_quote.py --self-test
python3 tools/trace_qt_quote.py QtIntakeSvr_20261222.log QuoteSvr_20261222.log --keyword 102683709 --output trace.json
python3 tools/trace_qt_quote.py QtIntakeSvr_20261222.log QuoteSvr_20261222.log --keyword QTR-实际编号 --output one-message.json
```

券码可能命中多次报价；先看候选receipt，再缩小检索。共享Parser结果也会展示其引用方，不把它们误称同一群消息。原文、原始FIX和Parser正文需保留DPS DEBUG；仅INFO仍可查编号、去向及结果，但无法恢复未记录/已截断正文。

QA隔离同群三接收人单笔报价：

```bash
python3 tools/trace_qt_quote.py qt-isolated.log quote-isolated.log --keyword 测试唯一原文 --expect-receipts 3 --expect-quotes 1 --expect-create-calls 1 --output qa-trace.json
```

本脚本四个自测在代码中分别注明目的、输入、期望；实连计数检查也有注释。多报价文本按预期调整quote/create数量。该命令只核对日志，不能代替客户端页面验收。

## 合并及验证范围

前序V1.10.63 / UID1321041506，适用最新main；Qt包括此前V62空值重放修复，Quote包括V63配置。包为V63之后Qt/Quote增量，Common、Notification、客户端无改动，无新表/新配置。保留QA构建POM及其他较新修改。

**先更新QuoteSvr，再更新QtIntakeSvr。** 新Qt的内部create请求携带可选intake.traceId/receiptId，旧Quote严格字段校验可能拒绝。新Quote兼容旧Qt，诊断字段在计算业务指纹之前移除。回退时先回退Qt；无需清Inbox、决策表或改业务ID。

本机Qt50项、Quote20项通过，无失败/跳过；含真实本机FIX套接字、真实PG隔离schema的群去重/重启及Quote入口幂等测试。最后错误分支日志调整后再跑5项通过。Python4项通过。Parser及网络下游在组件场景中有替身，不能当作生产Parser→真实网关→客户端完整端到端验收；未压测、未连接生产/QA FIX。QA需完整回归三副本、双边多笔、缓存复用、超时回退、重复重放及真实修改仍区分，并核对Quote响应/客户端缓存和页面。交付为PARTIAL候选。
