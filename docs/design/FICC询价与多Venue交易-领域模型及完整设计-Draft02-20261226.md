# FICC询价与多Venue交易：领域模型及完整设计

**Draft02 · 2026-12-26 · 评审稿，未实施**

**后续版本：** 当前评审请使用[双边交易闭环Draft03](FICC双边交易闭环-领域状态接口与数据设计-Draft03-20261226.html)。新版结合CFETS/STC，取消整体RFQ命名，补齐QT来价、内部询价、对手回复、回价和撤改成交；本稿保留为设计演进记录。

本稿按FIX业务语义和STC领域/消息分层重新组织，供用户评审。它替代Draft01作为下一轮设计讨论入口，**不代表接口、状态、建表或业务取舍已获批准**。本轮没有修改产品代码、前端、服务配置或数据库。

阅读版：[离线HTML](FICC询价与多Venue交易-领域模型及完整设计-Draft02-20261226.html)。依据：[FIX/STC源码研究](FIX与STC交易模型研究-领域对象与状态机-20261226.md)、[二期整体架构](../architecture/FICC二期整体架构-20261214.md)、[二期PT设计](../architecture/FICC二期-PTSvr交易后架构-20261214.md)、[QT文本撤改协议核查](QT文本报价发送与更新撤销-入参及追踪讨论-20261224.md)。FICC源码基线main `b31c8611`；STC证据版本沿研究稿。

**阅读顺序：** 第1章看本期边界；第3—5章看对象和状态；第7章看完整报文；第9章看数据库；第13章集中看待决事项。第4章的对应表连接对象、状态机、接口、表和验收用例，避免各章各说一套。

## 1. 产品定义、已定原则与分期

### 1.1 要实现的业务

交易员从客户报价、行情或自行录入的条款出发，经QT向指定对手发起询价、主动报价或回价；能查清报价来源、发给谁、历次内容、传输结果和业务结果；支持对原对外报价发起撤改，并为未来点价、执行、成交及其他Venue留下同一套业务模型。

QT是第一家外部场外交易网络。内部不以QT字段定义业务，也不把其他Venue都简化为文本发送。首期通过TEXT U41发送，不传结构化报价组；这不妨碍内部保存业务意图、明确的条款、版本及关联证据。

### 1.2 沿用的约束

- 现有FICC客户报价的quoteId、创建、确认、Refer及前端协议语义不变。新增对外交易功能有独立协议，前端由同事接入。
- 本方18035=1回显仍不创建对手报价；18035=2对手副本仍走现有QT/Parser路径。记录发送证据不能改变这个规则。
- 更新/撤销优先真实改变QT原报价；不擅自用改价/ref文字、撤旧建新或本地Refer充当外部操作成功。
- 热路径只做内存校验和有界入队；数据库、文件、外部访问、日志和输出后台执行。无全局业务大锁，无业务线程Future/join等待。
- 同对象及有依赖动作有序，跨对象并行；批量结果按输入顺序。最终一致，但不能重复成交、超额用量或把未知结果写成成功。
- 内部ID采用雪花ID；内容指纹只用于必要的幂等比较，不承担对象身份。

### 1.3 首期范围和后续能力

| 阶段 | 拟交付能力 | 明确边界 |
|---|---|---|
| P1：QT基础闭环 | 指定对手文本询价/报价/回价；CRM及来源关联；命令受理、U29状态追踪、历史明细、订阅补拉、重启恢复 | 建议先为非自动执行的可协商报价；承诺口径须D1确认。U29不等于对手接受或成交 |
| P1-G：首期撤改能力门槛 | 对原报价/报价批的正式撤销、更新入口和完整留痕 | 用户要求仍在首期目标内。必须验证TEXT新增后的原生撤改协议；未满足时功能保持未开放，不能把P1通过写成全部诉求完成 |
| P2：正式交易闭环 | 点价、执行订单、执行回报、数量协调、PT登记及更正 | 按Venue实际协商/订单流程接入；外部成交与内部确认不能混淆 |
| P3：多Venue与扩展 | IDEAL等适配、账号/服务分片、更完整查询恢复 | 复用领域合同，新增Venue能力档案和映射；不预设IDEAL当前接口权限 |

P1原生改单/撤价若无法实现，交给用户选择“继续核实供应商能力、允许明确标识的文字通知、暂缓该能力”。**本稿不替用户选择降级路径。** 普通聊天、群广播、一揽子原子成交和智能路由不是P1默认功能；其数据结构扩展见第12章。

### 1.4 QT能力事实与缺口

当前`QTradePublishMessage`生成U41，18044为消息号、18217固定1、18045固定N；TEXT只发送原文、不带结构化报价组。`QTradePublisher`按18044关联U29，尚未读取18217区分多次操作；其文件覆盖和等待方式也不能直接承接新设计。

供应商文档对文本广播仅明确新增；撤销章节和山证结构化实现不足以证明TEXT原批次可原生撤改。P1-G必须明确：原消息号/操作号怎样引用、整批和逐券作用范围、是否需结构化全量字段、U29究竟证明哪一步，以及能否查回原报价状态。详见已有[协议核查](QT文本报价发送与更新撤销-入参及追踪讨论-20261224.md)。

## 2. 总体架构与职责

![服务架构及命令、回报流](assets/venue-trading-draft02/architecture.svg)

| 服务/模块 | 唯一拥有的状态 | 对外协作 |
|---|---|---|
| 前端（同事负责） | 当前表单、授权视图及游标 | 提交明确业务命令，显示受理/传输/业务状态；不能用一次调用成功推导成交 |
| GW/登录 | 身份、连接及订阅路由 | 保留已有接口，新增RFQ主题路由；异步完成应答不占用接入线程 |
| QuoteSvr·EMS询价/协商模块 | Inquiry、Negotiation、QuoteSet、NegotiatedQuote、命令结果及领域事件 | 调用OMS快照；异步投递Venue命令，消费Venue证据 |
| QuoteSvr·EMS执行模块（P2） | ExecutionOrder、Execution及执行关联 | 处理接受/下单/撤改单，交接PT，按稳定编号协调OMS数量 |
| QuoteSvr·OMS | 现有客户报价、版本、可用量及预留 | 客户报价生命周期不被上行发送自动改变；未来共享数量由此唯一裁决 |
| QuoteSvr·PMS/VMS | 行情和按用户/视图的投影 | 消费业务变化；不拥有协商或执行决策 |
| QtIntakeSvr·QT适配模块 | 出站消息、发送尝试、FIX/U29证据、外部引用 | 管理已有QT会话，编码/发送/接收；不拥有正式成交或报价可用量 |
| FiccPTSvr（按二期规划） | 成交单、双方意见、条款版本及交易后流程 | 复用PROPOSED/EXECUTED分流和既有数量/回执合同，不再另造qt_trades |
| CRMSvr、用户/QT目录、Base | 参考资料及身份快照 | 首载/后台刷新；业务请求不临时同步查表或调用QT目录 |

初期不增加独立RFQSvr或消息中间件。EMS内模块经类型明确的内部总线解耦；跨QuoteSvr、QtIntakeSvr、PT复用DPS和持久补拉。以后可以迁出模块，领域对象和命令身份不随部署位置改变。

## 3. 领域对象及数据边界

![领域对象及数据关联](assets/venue-trading-draft02/domain.svg)

### 3.1 核心对象

| 对象 | 意义/粒度 | 关键属性 | 状态所有者 |
|---|---|---|---|
| SourceQuote | 现有FICC客户报价，既有quoteId | revision、来源、客户、券量价方向 | OMS；只引用，不复制其可用余额 |
| Inquiry | 一次询价需求 | inquiryId、条件、来源、有效期、关闭原因 | EMS；目标对手通过Negotiation关联 |
| Negotiation | 一次明确上下文的双边协商 | negotiationId、可选inquiryId、venue/环境、本方账号、对手、角色 | EMS；不是按两个账号永久合并所有聊天 |
| QuoteSet | 一次对外报价批/正文版本，可包含多个报价项 | quoteSetId、negotiationId、textRevision、正文、覆盖范围 | EMS；组织正文和批量关联，不代表全组原子成交 |
| NegotiatedQuote | 已明确的一券一方向报价项 | negotiatedQuoteId、quoteSetId、itemKey、条款版本、报价方/接收方、可执行性 | EMS；同一报价项有稳定ID及历次条款 |
| ExecutionOrder | 实际执行流程中的订单，P2 | orderId、被接受报价版本、请求链、累计/剩余量、待决操作 | EMS执行；普通发文本不生成假订单 |
| Execution | 外部执行事实或内部执行提案，按reportKind区分 | executionId、外部证据、关联订单/报价、价量、修正引用 | EMS；不是每条ExecutionReport都记为一笔成交 |
| Trade | PT成交及交易后单据，P2 | tradeId、执行引用、条款/双方意见、数量回执 | PT；与订单、报价身份分别保留 |

首期每次提交一个明确对手，便于确定身份和状态。界面一次选多人时，用批量工具逐目标提交、分别返回结果；不要求多个对手同时成功。该建议见D6，不改变现有底层publish支持多目标的能力。群是分发目标，不是双边对手；群回复产生明确对手后再建立Negotiation。

### 3.2 为什么增加QuoteSet，而不把多券原文当一笔Quote

FIX报价消息与业务对象不是一张表一对一的关系。本文内部NegotiatedQuote按一券一方向细分；同券Bid/Ofr可放在同一QuoteSet，适配器按Venue协议合成双边消息。两个方向不默认共享一次成交承诺。

纯文本未能可靠拆出报价项时，允许`QuoteSet + quotes=[]`，`structureState=UNSTRUCTURED`；仍完整保存业务用途、来源、对手和正文。不能把正文中随便一个数字填为价格，也不能据不可靠解析开放逐券撤销或点价。

已知来源可以保存`SOURCE_SNAPSHOT`条款作为参考；用户在新表单明确确认的条款标`USER_CONFIRMED`，后台解析候选标`PARSER_CANDIDATE`。只有满足动作要求的条款才能执行。修改正文不自动证明所有旧结构化字段仍正确。

P1的报价正文与对应外发记录始终保留；报价项来自可靠输入或确认后再挂接。补充结构化信息不是补发QT消息，不能再次触发发送。

### 3.3 值对象与不变量

| 值对象/规则 | 设计要求 |
|---|---|
| PartyIdentity | CRM机构/联系人、内部STC用户、Venue账号不同字段。发送身份由登录授权和后台快照解析，不能让客户端冒充任意owner |
| TradingTerms | 券/市场、BUY或SELL、方向所属方、PriceBasis、YieldBasis、价格、数量/单位、币种、交易日、清算条件、有效期 |
| PriceBasis | YIELD/CLEAN_PRICE/DIRTY_PRICE等内部枚举；不复用现有quoteType的数字，也不与FIX537 QuoteType混用 |
| SourceReference | 固定sourceQuoteId+revision，必要时关联sources及qt_received_messages；来源关联不转移对原报价的撤销权 |
| 外部引用 | 带venue、environment、账号作用域、引用类型、值和内部对象/版本。18033可能对应多笔，不能全局唯一 |
| 修改 | 已确认条款版本与拟修改版本同时保留；拒绝/超时不提前覆盖有效条款 |
| 幂等 | 同一认证主体+操作主题+requestId同内容复用原命令；不同内容明确冲突。ID用雪花，指纹仅比较内容 |
| 顺序 | 用户命令、Venue回报、超时和持久化完成都回到同对象队列；时间戳不当作业务顺序 |

### 3.4 FIX范式如何落到本方案

下表是语义对应，不是要求QT支持标准消息或让前端发送FIX。QT私有U41/U29由适配层转换；例如QT字段18045的Z值不等于FIX标准MsgType=Z。

| FIX语义及常见消息 | 本方案对象/动作 | 保留的关键思想 |
|---|---|---|
| QuoteRequest（R） | Inquiry、RequestQuote | 询价身份与回应报价身份分开；一次询价可以有多份回应 |
| Quote（S） | QuoteSet、NegotiatedQuote及版本 | 报价方/接收方、明确条款、有效期、报价性质；双边或批量编码不等于单一业务对象 |
| QuoteResponse（AJ） | Accept/Counter/Pass等回应 | 回应引用具体报价及条款；接受请求不等于执行事实 |
| QuoteCancel（Z）、QuoteStatusReport（AI） | 撤价命令与报价状态证据 | 撤销请求、状态回报分开；按实际支持的范围撤销 |
| NewOrderSingle（D）、OrderCancelRequest（F）、OrderCancelReplaceRequest（G） | Order及每次请求 | 稳定内部订单ID、外部请求链、最近被接受条款；拒绝改单不覆盖原单 |
| ExecutionReport（8）、OrderCancelReject（9） | 订单状态事件、成交事实、撤改拒绝 | 区分ExecType发生了什么与OrdStatus当前状态；撤单在途仍可能成交 |
| TradeCaptureReport（AE）及交易后流程 | PT成交登记/更正 | 交易后记录不同于报价或执行请求；原成交及修正关系保留 |

这里不承诺P1实现全部FIX枚举。STC可借鉴的是RFQ对象/Facade、Maker/Taker角色、按业务键队列及Venue适配边界；其私有状态枚举和未完成分支不作为正确性依据。详细源码和标准来源见研究稿。

## 4. 对象—状态机—接口—表—测试对应表

| 对象/边界 | 状态转换编号 | 客户端或服务入口 | 主表/明细 | 验收族 |
|---|---|---|---|---|
| Inquiry | I01—I04 | `ficc.rfq.request`、`ficc.rfq.inquiry.close/get` | rfq_inquiries | R01、R07 |
| Negotiation | N01—N04 | request/quote.send创建；`ficc.rfq.negotiation.get` | rfq_negotiations | R02、R08 |
| QuoteSet/NegotiatedQuote | Q01—Q08 | `ficc.rfq.quote.send/replace/cancel/get` | rfq_quote_sets、rfq_quotes、rfq_quote_versions | R03—R06、R09 |
| 报价回应 | N03、O01 | `ficc.rfq.response`，P2或能力开放后 | rfq_commands及被回应对象 | R10、R11 |
| Command | C01—C06 | 所有写命令、`ficc.rfq.command.get` | rfq_commands | R12—R14 |
| 传输 | M01—M07 | 内部Venue命令/报告 | venue_messages、venue_send_attempts、venue_receipts | R15—R18 |
| 事件与恢复 | 各对象转换 | stream/view/events、内部补拉 | rfq_events、rfq_inbox、rfq_consumer_offsets | R19—R22 |
| 来源/外部引用 | 不独立制造交易状态 | quote.get/trace.get | rfq_source_links、rfq_external_refs | R23、R24 |
| ExecutionOrder（P2） | O01—O07 | `ficc.order.submit/cancel/replace/get` | execution_orders、execution_order_requests | R25—R28 |
| Execution/PT（P2） | E01—E04 | 复用`ficc.execution.internal.reports/receipts`及PT接口 | executions、既有PT规划表 | R29—R32 |

斜杠为同前缀简写；下文给出字段和状态规则。全部新主题为建议，不是已注册接口。

## 5. 状态机和业务转换

### 5.1 状态表达原则

对象`revision`随可见业务状态递增；`termsRevision`只随条款变化递增。命令自身有commandId和结果；发送另有messageId及回执状态。三个维度不能相互替代。

`externalState=UNVERIFIED`表示从未取得足够业务确认；`UNKNOWN`表示已有在途操作但结果不明。二者都不是FAILED。旧状态与新事件冲突时按关联、因果和版本处理，不按枚举大小覆盖。

![报价撤改及传输状态](assets/venue-trading-draft02/state.svg)

### 5.2 Inquiry与Negotiation

| 编号 | 当前状态/输入 | 条件 | 变化和后续动作 |
|---|---|---|---|
| I01 | 无对象，RequestQuote | 权限、对手和输入有效 | 建Inquiry OPEN、Negotiation OPEN、命令及待发事件 |
| I02 | OPEN，收到关联报价 | 证据关联有效 | 加报价，不把询价直接置成交；hasQuotes由明细推导 |
| I03 | OPEN，CloseInquiry | expectedRevision正确 | 置CLOSED及原因；**仅关闭本地继续询价入口**，不撤外部报价/订单 |
| I04 | OPEN，到期 | 到期事件版本有效 | EXPIRED；保留所有未决执行核查责任 |
| N01 | 无协商，主动报价 | 明确对手及本方账号 | 建OPEN协商，不要求伪造Inquiry |
| N02 | OPEN，对手新价/还价 | 关联目标与角色有效 | 新建报价/条款版本，记录回应关系 |
| N03 | OPEN，Accept/Counter/Pass | 报价版本/有效期/权限/能力满足 | 接受进入执行流程；还价生成关联新报价；Pass仅结束该轮回应 |
| N04 | 协商结束/到期 | 不再允许新动作 | CLOSED/EXPIRED；未完成命令另行完成或核查，不被清空 |

多对手扩展时各Negotiation独立，Inquiry父层可以汇总；一个对手拒绝不能关闭其他分支。P1未开放自动业务关联时，收到的候选关联不触发N02/N03，只保存待核对证据。

### 5.3 报价批和报价项

QuoteSet保存当前正文版本及结构化范围；不设置一个笼统“整批成交”状态。它展示子项和传输的汇总，可能为PARTIAL。报价项保存`localState`、`externalState`、`pendingCommandId`，避免一个status掩盖差异。

| 编号 | 输入 | 条件 | 状态变化/持久效果 |
|---|---|---|---|
| Q01 | SendQuote | 对手与正文通过校验 | 建QuoteSet；明确条款建报价项及版本；localState=OPEN，externalState=UNVERIFIED，发命令 |
| Q02 | U29受理/拒绝 | 确切对应本次消息 | 更新传输/命令结果，不擅改externalState为ACTIVE或成交 |
| Q03 | Venue确认报价生效 | 能力档案明确该回报语义，关联成功 | 对应报价externalState=ACTIVE；保存证据引用 |
| Q04 | ReplaceQuote | 原对象/版本及范围正确，能力已开 | 保存PROPOSED条款/正文，pendingCommandId=C；原有效版本继续保留 |
| Q05 | 改价接受或拒绝 | 回报对应C及目标版本 | 接受才推进有效条款；拒绝关闭C、保留最新已知有效事实，不回滚其他成交 |
| Q06 | CancelQuote | 范围可精确定位，能力支持 | pendingCommandId=C，取消中；不立刻把外部报价标撤销 |
| Q07 | 撤价确认/拒绝 | 确切业务回报 | 确认仅撤目标范围；拒绝仅完成命令。整批部分成功保留逐项结果 |
| Q08 | 超时、迟到、到期 | 原命令关联、版本/事件检查 | 超时UNKNOWN；迟到结果继续处理；到期不删除在途动作 |

P1纯文本没有明确信息时不发生Q03。P1-G若QT仅能整批撤销，QuoteCancel只允许QUOTE_SET；若用户请求ITEMS，返回CAPABILITY_UNSUPPORTED，不扩大范围。纯文本改价若供应商要求结构化字段，须先由用户决定是否允许这条例外。

### 5.4 命令与传输状态

| 编号 | Command状态 | 意义/推进 |
|---|---|---|
| C01 | 受理前校验失败 | 不创建业务对象、不发QT，返回业务错误及requestId；未生成commandId时command.get返回NOT_FOUND。只有已经可靠受理的命令保证按原requestId返回保存结果，不能凭空承诺未落库校验错误永久可查 |
| C02 | ACCEPTED | 建议定义为对象、命令和待发事件已可靠保存，尚未承诺QT结果；见D4 |
| C03 | DISPATCHING / AWAITING_RESULT | 已派发/等待相应范围的证据 |
| C04 | SUCCEEDED / PARTIAL / REJECTED | 必须带resultScope及目标结果；TEXT发送成功只表示TRANSPORT_ACCEPTANCE |
| C05 | UNKNOWN | 结果不明，保存原身份核查；不是允许自动重发的失败 |
| C06 | 明确迟到结果 | 从UNKNOWN推进到确定结果，审计记录不覆盖原超时事实 |

| 编号 | Transport状态/事件 | 处理 |
|---|---|---|
| M01 | PREPARED | 已保存不可变目标、正文、映射配置和外部编号 |
| M02 | SEND_STARTED | 后台持久记录发送意图后发出；崩溃窗口保守视为可能发送 |
| M03 | SENT | 本机发送动作成功，不代表对手受理 |
| M04 | ACKNOWLEDGED / PARTIAL / REJECTED | 保存U29总码及逐目标/条目明细；不丢弃业务错误信息 |
| M05 | 超时/断开 | UNKNOWN，原消息记录不删除、不换编号自动重发 |
| M06 | 迟到U29/Reject | 按消息/操作/目标作用域匹配，更新状态并产生证据事件 |
| M07 | 查询或人工核查结论 | 附证据和操作者；不提供任意“强制成功”开关 |

建议先不提供通用retry按钮。确认未发出或明确可安全重试的情况，按独立策略开放；保留原业务命令和尝试链。FIX会话重传仍由引擎负责，不能与创建新业务消息混为一谈。

### 5.5 订单、执行和PT的P2状态

| 编号 | 事件 | 更新/约束 |
|---|---|---|
| O01 | 接受明确报价或SubmitOrder | 校验版本、期限和数量策略；建内部稳定orderId及首次请求；不直接认定成交 |
| O02 | Venue新单确认/拒绝 | NEW或REJECTED；拒绝归原命令 |
| O03 | 有效执行回报 | 增加一次执行事实，更新cumQty/leavesQty；ExecType与OrdStatus分别映射 |
| O04 | 发撤单 | 保存新请求ID和PENDING_CANCEL；仍处理成交 |
| O05 | 撤单确认/拒绝 | 确认后剩余可执行量为0；拒绝不回滚期间成交 |
| O06 | 改单请求/回报 | 保存拟改条款及请求链；接受才推进，拒绝保持最近被接受版本 |
| O07 | 未知、重传、迟到 | 原请求核查；ExecID去重/修正；禁止迟到New覆盖全成 |
| E01 | 内部撮合提案 | 沿用PT reportKind=PROPOSED，进入既有双方确认/数量流程 |
| E02 | 外部真实执行 | 保留EXECUTED事实，数量协调和PT交接分别追踪；不能改成待确认报价 |
| E03 | PT登记完成 | 绑定tradeId，重复交接复用原记录；不重复扣量 |
| E04 | 成交更正/撤销 | 新修正事件引用原execution/trade，保留历史；不是Quote REF |

**对上一研究稿的补充校正：** 12/14 PT稿已明确PROPOSED/EXECUTED区分，不需要再发明这两个概念。尚需细化的是外部执行先成立、OMS数量回执尚未完成时如何交接。现有PT合同要求EXECUTED携带数量证据；D3给出扩展建议，未经确认不改该合同。

示例：总量1000万、已成400万时发撤单；期间又成200万，再确认撤剩余400万。最终cumQty=600、leavesQty=0；不能写成剩余400仍可成交。若剩余先全成，撤单被拒，结果应为全成并记录撤单拒绝。

## 6. 首期流程与故障恢复

![从提交到传输回报的时序](assets/venue-trading-draft02/sequence.svg)

### 6.1 提交与可靠派发

1. 前端提交RequestQuote或SendQuote；服务认证身份，读取完整内存身份/权限/来源快照。未就绪时明确拒绝受理，不在热路径回源。
2. 同协商队列校验状态和版本，生成对象、命令、事件、不可变派发内容。建议等待后台事务完成的**异步完成通知**后返回ACCEPTED_DURABLE；业务线程不等待。
3. 正常路径由提交完成时仍在内存中的批次派发DPS，不为每次发送再读数据库。数据库outbox只用于可靠补发和恢复核查。
4. QT适配器按内部eventId幂等受理，后台保存PREPARED消息；发送工作线程按会话/账号限速，记录SEND_STARTED后使用当前FIX会话。
5. 回执进入有界接收队列，后台保存证据、更新传输状态并发布报告；EMS按命令/对象关联处理，提交后更新用户视图。
6. 若客户端未收到受理回复，重复相同requestId复用命令；不另外发送同一报价。

两个服务各有持久接收责任，允许至少一次投递。丢失内部应答时，查原message/event记录；不得重新分配业务ID。不是分布式事务，也不承诺外部QT端到端恰好一次。

### 6.2 正式改价/撤价

由原报价批/报价项解析原本方账号、目标、正文版本、外部关联和可操作范围；客户端不能改换原接收人。改价保存拟改全量条款，撤价保存目标版本及范围。

同一目标已有在途撤改时，建议先返回OPERATION_PENDING，待其明确后再受理依赖动作（D5）；无关对象继续。供应商若允许并发请求链，后续按档案扩展，不默认开放。

外部未确认前，原有效条款仍保存；不得调用现有`ficc.quote.refer`来替代外部撤价。客户端显示取消中/未知和最后已确认状态。正式撤价的结果范围须为QUOTE_EFFECT，不能用TRANSPORT_ACCEPTANCE冒充。

### 6.3 下行关联与来源回溯

关联按证据强度分为EXACT、CANDIDATE、MANUAL_CONFIRMED。明确外部请求/报价关联并且作用域匹配才自动EXACT；相同券+方向、同原文、时间接近仅为候选。

18033、117等均按真实语义保存。一个协商号可对应多券/多接收副本；117=-10000不建立“唯一报价”索引。Parser派生报价仍有自己的FICC quoteId，通过现有sourceMessageId及新增source_link关联，不伪造QT原始报价ID。

从任意上行对象可沿`source_links → quotes/sources → qt_received_messages`追溯；找不到可靠receiveId时返回关联缺失/候选，不以模糊SQL挑一条当精确命中。历史来源ID保留，但旧记录归档或删除后接口明确返回SOURCE_ARCHIVED/NOT_AVAILABLE。

### 6.4 崩溃、容量、日切

- PREPARED且无发送意图的记录可恢复派发；已有SEND_STARTED而无明确结果的记录置UNKNOWN，不能靠缺少SENT记录推断没发。
- 有界队列满：受理前明确BUSY；已可靠受理命令保留恢复责任，不回退到调用线程执行I/O。
- 数据库慢时暂停新外发受理，适配器优先处理已有回执。内存及落盘均长期不可用、且Venue又不支持查询/重放时，无法保证回执证据零丢失；必须告警并进入核查，D7明确故障策略，不能把此情况写成自动恢复成功。
- 终态按保留策略归档，活跃/UNKNOWN/未确认撤改不随零点清空。缓存只是有界工作集，重启从快照和未完成记录恢复，不全量装入历史原文。
- 沿用现有STC主从接入方式，只有当前主实例可写入和使用该FIX会话。主权切换与业务校验错误分开处理；不能为业务失败断开FIX。未来自动切主还须验证fencing、发送边界和未知结果恢复，本文不宣称已有完整HA保证。

## 7. 接口合同（评审草案）

### 7.1 公共约定

沿用GW/DPS JSON信封`Code/Msg/Data/requestId`。新增写接口为异步业务命令：`Code=0000`只代表Data.acceptanceScope对应的受理阶段，最终结果通过command.get和新增流查询。**既有quote.create/refer等接口返回含义不变。**

ID、revision和sequence在JSON中用字符串；金额、价格、收益率、数量用十进制字符串；时间ISO8601带偏移；数据库统一timestamptz。未知值用null/缺失，不能用0或空串表示“未算出”。

登录身份决定ownerUserId。body不接受任意owner覆盖；senderVenueAccount由后端验证本方身份。接收目标优先提交目录targetId及版本，服务端解析并冻结账号和CRM快照；不能把测试账号映射拿到生产使用。

| 主题 | 必填/条件字段 | 返回/限制 | 阶段 |
|---|---|---|---|
| `ficc.rfq.capabilities.query` | venue、environment；可选本方账号 | 版本化能力、文本长度/目标限制、结果证据范围 | P1 |
| `ficc.rfq.targets.query` | 搜索/CRM条件、分页游标 | 已缓存可用目录；无权限/未就绪明确返回，不同步查QT | P1 |
| `ficc.rfq.request` | requestId、target、text；可选criteria、sourceRefs、expiresAt | Inquiry/Negotiation/Command身份 | P1 |
| `ficc.rfq.quote.send` | requestId、target或negotiationId、text；可选quotes、sourceRefs、replyTo | QuoteSet、已明确的报价项ID、Command身份 | P1 |
| `ficc.rfq.quote.replace` | requestId、quoteSetId、expectedRevision、scope、完整拟改正文/条款 | 命令；保留原有效版本；不支持时拒绝且不发送 | P1-G |
| `ficc.rfq.quote.cancel` | requestId、quoteSetId、expectedRevision、scope、原因可选 | 撤价命令；实际作用对象和结果逐项可查 | P1-G |
| `ficc.rfq.inquiry.close` | requestId、inquiryId、expectedRevision、reason | 本地询价结束；不是外部撤价 | P1 |
| `ficc.rfq.response` | requestId、negotiationId、quoteRef、responseType；接受/还价所需条款 | ACCEPT/COUNTER/PASS按能力校验；不直接回成交 | P2/独立能力门槛 |
| `ficc.rfq.inquiry.get` | inquiryId | 对象、分支和命令摘要 | P1 |
| `ficc.rfq.negotiation.get` | negotiationId | 双方、询价、报价批和状态 | P1 |
| `ficc.rfq.quote.get` | quoteSetId或negotiatedQuoteId，二选一 | 正文、版本、条款、命令、传输与来源 | P1 |
| `ficc.rfq.command.get` | commandId；或原topic+requestId | 受理与最终结果；权限按原对象 | P1 |
| `ficc.rfq.history.query` | 日期范围、过滤、pageSize、cursor | 基于授权范围分页，最多200行建议值 | P1 |
| `ficc.rfq.trace.get` | commandId或messageId或对象ID | 来源→命令→外发→回执→后续对象，按权限裁剪 | P1 |
| `ficc.rfq.stream.open/close`、`view.open/query/close`、`events.query` | 会话、视图和游标 | 新流；不复用旧quote流的sequence | P1 |

P2新增`ficc.order.submit/cancel/replace/get`，按O系列状态机验证，字段见7.5。未来成交继续使用二期PT命名空间，不增加一个含糊的通用execution.submit来包办报价、撤单和成交。

### 7.2 文本报价完整例子

所有编号和价格均为示意；sourceRef只有用户确实选取来源时才传。quotes可为空；有条款时必须与正文核对，不因字段存在就宣称可执行。

```json
{
  "requestId": "CLIENT-RFQ-001",
  "venue": "QT",
  "environment": "PRL",
  "target": {"targetId": "DIR-EXAMPLE-01", "directoryVersion": "18"},
  "text": {"preText": "示例券.IB ofr 2.90 2000万 T+1", "postText": ""},
  "quoteNature": "NEGOTIABLE",
  "quotes": [{
    "itemKey": "line-1",
    "securityId": "EXAMPLE.IB",
    "side": "SELL",
    "sidePerspective": "QUOTE_ORIGINATOR",
    "priceBasis": "YIELD",
    "yieldBasis": "MATURITY",
    "price": "2.90",
    "quantity": "2000",
    "quantityUnit": "WAN",
    "currency": "CNY",
    "settlement": {"settlType": "2", "tradeDate": "2026-12-28"}
  }],
  "sourceRefs": [{"quoteId": "Q-EXAMPLE", "revision": "3", "role": "CUSTOMER_SOURCE"}]
}
```

这里settlType沿用当前FICC字典，由边界转换到Venue；枚举的含义不在新协议中重新定义。现有U41 preText/postText各300字符限制先保留，能力接口返回实际限制；本期不默认拆长文本或截断。纯文本QT发包不携带上述quotes结构化组，这些条款用于内部审计和后续业务。

受理回包：

```json
{
  "Code": "0000", "Msg": "已受理", "requestId": "CLIENT-RFQ-001",
  "Data": {
    "commandId": "CMD-101", "commandState": "ACCEPTED",
    "acceptanceScope": "DURABLE_LOCAL",
    "negotiationId": "NEG-101", "quoteSetId": "QS-101", "revision": "1",
    "quotes": [{"itemKey": "line-1", "negotiatedQuoteId": "NQ-101", "termsRevision": "1"}],
    "resultScope": "TRANSPORT_ACCEPTANCE"
  }
}
```

收到匹配U29后的command.get示例：

```json
{
  "Code": "0000", "Msg": "成功", "requestId": "QUERY-001",
  "Data": {
    "commandId": "CMD-101", "commandState": "SUCCEEDED",
    "resultScope": "TRANSPORT_ACCEPTANCE",
    "businessEffect": "UNVERIFIED",
    "messageId": "MSG-101", "transportState": "ACKNOWLEDGED",
    "venueResult": {"messageId": "QTO-EXAMPLE001", "operationSequence": "1", "code": "0"},
    "targets": [{"targetId": "DIR-EXAMPLE-01", "state": "ACKNOWLEDGED"}]
  }
}
```

不能显示“对方已读”“已接受该价格”或“已成交”。目标/条目回执缺失时保留未知，不能依据总码补造全部明细成功。

### 7.3 撤价、改价与回复

```json
{
  "requestId": "CLIENT-CANCEL-002",
  "quoteSetId": "QS-101", "expectedRevision": "4",
  "scope": {"kind": "ITEMS", "quotes": [{"negotiatedQuoteId": "NQ-101", "termsRevision": "1"}]},
  "reason": "撤回本方报价"
}
```

`scope.kind=QUOTE_SET`时不传quotes，服务端冻结整批确切成员和正文版本。ITEMS必须全都属于该报价批；不能为了适配QT而扩大到整批。尚不支持时返回非成功Code和`error.type=CAPABILITY_UNSUPPORTED`，无发送副作用。

```json
{
  "requestId": "CLIENT-REPLACE-003",
  "quoteSetId": "QS-101", "expectedRevision": "4",
  "scope": {"kind": "ITEMS", "quotes": [{"negotiatedQuoteId": "NQ-101", "termsRevision": "1"}]},
  "proposedText": {"preText": "示例券.IB ofr 2.85 2000万 T+1", "postText": ""},
  "proposedQuotes": [{
    "negotiatedQuoteId": "NQ-101", "securityId": "EXAMPLE.IB",
    "side": "SELL", "sidePerspective": "QUOTE_ORIGINATOR",
    "priceBasis": "YIELD", "yieldBasis": "MATURITY", "price": "2.85",
    "quantity": "2000", "quantityUnit": "WAN", "currency": "CNY",
    "settlement": {"settlType": "2", "tradeDate": "2026-12-28"}
  }]
}
```

拟改为完整目标条款，不是任意JSON patch；哪些字段允许改变取决于Venue能力。原接收方/本方账号来自档案，不接受客户端替换。source quote的价格不因这次对外改价被覆盖。

回复有两种不同动作：P1回价使用quote.send的`negotiationId + replyTo`关联原报价，再发送本方新正文；P2接受/还价协议使用responseType。P1不把一条“成交”文字解释为ACCEPT。

```json
{
  "requestId": "CLIENT-ACCEPT-004", "negotiationId": "NEG-101",
  "quoteRef": {"negotiatedQuoteId": "NQ-201", "termsRevision": "2"},
  "responseType": "ACCEPT", "quantity": "500", "quantityUnit": "WAN"
}
```

上例为P2合同示意，未开放时明确拒绝。服务端必须校验接受的是对手哪一版本、是否有执行资格、方向/数量和本方账户，不凭quoteId存在就执行。

### 7.4 查询、推送和补消息

history.query建议必填beginTime/endTime，过滤字段白名单：venue、counterpartyId、securityId、commandState、transportState、businessState、sourceQuoteId。pageSize默认50、最大200；按createTime和唯一ID稳定排序，用不透明cursor续页，避免增长时offset漏/重。大区间耗时单独记录扫描/筛选/序列化耗时，不在服务大锁内查历史。

新增RFQ流按用户授权投影，每用户独立epoch/sequence；sequence不是全局业务编号。stream.open先订阅，view.open返回固定版本快照和水位，后续推送接续；缺口通过events.query补拉，越保留窗口明确要求重开，不默默从当前点继续。

```json
{
  "Code": "0000", "Msg": "成功", "kind": "UPDATE",
  "streamId": "RFQS-501", "epoch": "USER-EPOCH-8", "sequence": "43",
  "events": [{
    "eventId": "RFE-601", "eventType": "TRANSPORT_ACKNOWLEDGED",
    "aggregateType": "QUOTE_SET", "aggregateId": "QS-101", "aggregateRevision": "5",
    "commandId": "CMD-101", "resultScope": "TRANSPORT_ACCEPTANCE",
    "transportState": "ACKNOWLEDGED", "externalState": "UNVERIFIED"
  }]
}
```

视图不参与交易判断。权限收回要清除投影，补拉按同一权限执行；同一用户多会话不改变对象ID。客户端幂等按流游标及事件身份，不能按展示时间去重。

### 7.5 P2订单及PT合同

order.submit输入：requestId、negotiatedQuoteId/termsRevision或明确独立条款、BUY/SELL、quantity/unit、timeInForce、本方执行账户；order.cancel输入orderId、expectedRevision；order.replace另带完整拟改条款。内部orderId稳定，外部ClOrdID/OrigClOrdID记录每次请求链，改单被拒不推进acceptedRequestId。

执行回报内部合同至少含eventId、executionId、executionRevision、reportKind、venue/environment、externalExecutionRef、orderRef/quoteRefs、条款、执行时间、quantityReceiptRef和证据。复用二期`ficc.execution.internal.reports`及`receipts`，新增字段兼容性单独评审。无执行唯一引用的报文进入核查，不能直接重复增加成交量。

### 7.6 错误和能力档案

错误继续用现有非成功Code，新增可读error.type：REFERENCE_NOT_READY、SOURCE_VERSION_CHANGED、TARGET_NOT_AUTHORIZED、CAPABILITY_UNSUPPORTED、VERSION_CONFLICT、OPERATION_PENDING、IDEMPOTENCY_CONFLICT、BUSY。具体数值码实施时复用已有注册表，不在草案猜占号。

能力档案按venue+environment+账号权限版本化：textSend、requestQuote、nativeAmend、nativeCancel、cancelScope、quoteResponse、execute、statusQuery、idempotentSend、maxTextLength、rateLimit、ackMeaning。布尔以外还需作用范围和证据定义；QT配置热更新只影响新命令，已受理命令固定档案/编码版本，不能重启后换策略重发。

## 8. 内部接口和并发模型

| 方向 | 建议消息 | 关键合同 |
|---|---|---|
| EMS→Venue适配器 | VenueCommand | eventId、commandId、对象/版本、类型、冻结目标/正文、capabilityVersion；不是任意action字典 |
| 适配器→EMS | VenueReport | reportId、原command/message身份、TRANSPORT或BUSINESS证据、逐项结果、原始记录引用 |
| EMS↔OMS | 现有规划QuantityCommand/Receipt | 按稳定操作号预留/提交/释放/查询，跨Venue共用一个资源所有者 |
| EMS↔PT | 既有规划ExecutionReport/Receipt | 同execution身份幂等交接；PROPOSED/EXECUTED明确区分 |
| 服务间补拉 | 分片/生产者epoch及游标 | 不能以全局sequence把所有业务串行化；越窗口走快照/未决对账 |

每个Negotiation和所属报价批/项归一个逻辑分片；同一对象只由一个所有者改状态。新Inquiry和首个Negotiation在创建协调器完成身份分配，后续跨分支汇总异步推进。未来独立多券子协商可进一步拆分；具有整批依赖的动作需协调，不能简单把一个批次同时丢给多线程写同一状态。

OMS仍按券或共享数量资源有序；P2订单按orderId有序；PT按tradeId有序；VMS按view有序。跨模块采用因果命令和回执，不持锁等待。正常状态转换产生不可变变更批，由后台持久化/输出线程处理；提交完成再回投对象队列。

建议配置有界预算：全局仅做容量计数，不持业务锁；每账号发送限流、每分片待决命令数、未落库字节数、用户推送队列上限分别控制。批量请求切片，避免一段多券文本长期独占工作线程。具体线程数/容量在实施基线测试后定，不把笔记本参数当生产容量。

## 9. 数据库结构与事务边界

### 9.1 通用约定

使用各服务已有配置指定的FICC schema，**不硬编码sales_trading或ficc_salestrading3，也不新建一套默认schema**。本章是字段设计，不是可执行迁移。实际迁移需版本化、可核验，并与源码启动/Jenkins配置同时交付。

PK内部ID为`varchar(64)`；revision为`bigint`；价量`numeric(24,8)`；时间`timestamptz`；状态`varchar(32)`；枚举由应用版本检查。业务对象/表按owner、日期、状态、券等查询字段建正式列，JSON只承载扩展、快照或原始报文。

下表以`!`表示NOT NULL，其余可空；服务本地父子可以外键，跨服务/历史归档引用不加级联删除。所有表禁止通过删除审计记录来“重试”。建议P1建实际需要表，P2表只在P2迁移时建立。

### 9.2 EMS领域主表

| 表 | 字段（类型/约束） | 说明/索引 |
|---|---|---|
| `rfq_inquiries` | inquiry_id PK；owner_user_id varchar64!；revision bigint!；lifecycle varchar32!；close_reason varchar64；criteria jsonb；expires_at timestamptz；created_at/updated_at timestamptz! | 请求条件可为明确券或条件集合；索引(owner_user_id,created_at DESC,inquiry_id)，未终态到期索引 |
| `rfq_negotiations` | negotiation_id PK；inquiry_id FK可空；owner_user_id!；venue/environment varchar32!；sender_account varchar128!；counterparty_key varchar128!；crm_org_id/contact_id varchar64可空；party_snapshot jsonb!；role varchar16!；revision bigint!；lifecycle!；created_at/updated_at! | 不按账号对全局唯一；每次业务上下文独立。索引(inquiry_id)、(owner_user_id,created_at DESC,negotiation_id)、(venue,environment,counterparty_key) |
| `rfq_quote_sets` | quote_set_id PK；negotiation_id FK!；origin_role varchar16!；revision bigint!；text_revision bigint!；pre_text/post_text text!；structure_state varchar32!；local_state varchar32!；pending_command_id varchar64；expires_at timestamptz；created_by varchar64!；created_at/updated_at! | 当前本地正文版本；拟改正文另存命令，旧正文在不可变命令/外发档案。无结构化子项时仍能追踪整段撤改命令。索引(negotiation_id,created_at,quote_set_id)。聚合显示状态由成员/命令计算，不伪造整批成交 |
| `rfq_quotes` | negotiated_quote_id PK；quote_set_id FK!；item_key varchar64!；security_id varchar64!；side varchar8!；origin_party_key varchar128!；revision bigint!；current_terms_revision bigint!；venue_confirmed_terms_revision bigint；local_state/external_state varchar32!；pending_command_id varchar64；expires_at timestamptz；created_at/updated_at! | UNIQUE(quote_set_id,item_key)。current为已记录本地条款，外部确认版本可空；不能混为一谈。security/side为该项身份，跨券/换方向应新项。索引(security_id,updated_at DESC,negotiated_quote_id)、(quote_set_id) |
| `rfq_quote_versions` | negotiated_quote_id FK!；terms_revision bigint!；command_id varchar64!；version_state varchar32!；price_basis/yield_basis varchar32；price/quantity numeric(24,8)；quantity_unit/currency varchar16；trade_date/settlement_date date；settl_type varchar16；quote_nature/terms_origin varchar32!；expires_at timestamptz；terms_extension jsonb!；created_at timestamptz! | PK(negotiated_quote_id,terms_revision)。版本内容不可变；PROPOSED/ACCEPTED/REJECTED状态记录相应命令结果。数量非负；可执行要求由动作校验，不因允许NULL就放开执行 |

`rfq_quotes`版本指针指向版本表；父项与版本一起提交。若数据库建立双向外键，版本指针约束须延迟到事务提交检查，不能按不可满足的立即循环外键建表。首次发送版本为LOCAL_RECORDED；只有业务证据才能标为ACCEPTED并设置venue_confirmed_terms_revision。拟改为PROPOSED，成功后推进current及外部确认版本，拒绝保留旧版本，拟改记录继续留存。字段内容不可变，version_state的转换须有事件审计。没有可靠券/方向时不插rfq_quotes，用QuoteSet记录未结构化报价。

### 9.3 命令、事件与来源

| 表 | 字段（类型/约束） | 唯一性/索引 |
|---|---|---|
| `rfq_commands` | command_id PK；actor_user_id varchar64!；topic varchar128!；request_id varchar128!；aggregate_type varchar32!；aggregate_id varchar64!；expected_revision bigint；command_type varchar32!；state/result_scope varchar32!；request_fingerprint varchar64!；request_payload jsonb!；result_payload jsonb；capability_version varchar64!；created_at/updated_at!；last_error_type varchar64 | UNIQUE(actor_user_id,topic,request_id)；指纹冲突须比较规范内容。索引(aggregate_id,created_at,command_id)及未终态(state,updated_at)。目标成员及版本冻结在request_payload，不根据后来的批次成员重算 |
| `rfq_events` | event_id PK；aggregate_type/id!；aggregate_revision bigint!；event_ordinal integer!；event_type varchar64!；command_id/causation_id/trace_id varchar64；payload jsonb!；created_at!；partition_key varchar128!；publish_state varchar32! | UNIQUE(aggregate_type,aggregate_id,aggregate_revision,event_ordinal)。同一版本可多个事件，不能只对revision唯一。待发索引(publish_state,partition_key,created_at,event_id) |
| `rfq_inbox` | producer varchar128!；event_id varchar64!；fingerprint varchar64!；command_id varchar64；payload jsonb!；processing_state varchar32!；received_at/processed_at timestamptz | PK(producer,event_id)；输入去重和处理结果与领域变更同事务。保留期不能短于补拉/恢复窗口 |
| `rfq_consumer_offsets` | consumer_id varchar128!；producer/partition_id varchar128!；epoch varchar64!；cursor varchar256!；updated_at! | PK(consumer_id,producer,partition_id)；仅持久化已提交处理的连续位置，不越过未处理缺口 |
| `rfq_source_links` | link_id PK；aggregate_type/id!；negotiated_quote_id可空；source_quote_id varchar64；source_quote_revision bigint；source_message_id varchar128；receive_id varchar64；relation_role varchar32!；match_type varchar32!；evidence jsonb!；created_at! | 至少一个来源键；来源键索引及(aggregate_type,aggregate_id)。EXACT/CANDIDATE/MANUAL_CONFIRMED分开；跨服务不级联删除 |
| `rfq_external_refs` | ref_id PK；venue/environment/account_scope varchar128!；reference_type varchar64!；reference_value varchar256!；aggregate_type/id!；aggregate_revision bigint；cardinality varchar16!；evidence_id varchar64；created_at! | 检索(venue,environment,account_scope,reference_type,reference_value)为普通索引；去重同一映射行，不强行把18033等引用设为一对一 |

权限投影和用户流可以复用现有VMS基础设施；如现有存储不能持久补拉，需增加RFQ投影事件存储，独立按userId/epoch/sequence索引，不能以rfq_events全局ID直接替代用户连续游标。具体复用点在实施前核对，不以“已有VMS”冒充该功能已经具备。

### 9.4 QtIntake适配器存储

| 表 | 字段（类型/约束） | 说明/索引 |
|---|---|---|
| `venue_messages` | message_id PK；producer/event_id varchar128!；command_id varchar64!；venue/environment!；sender_account!；target_type/target_id!；quote_set_id可空；operation_kind varchar32!；original_message_id varchar64；external_message_id varchar64!；external_operation_sequence bigint!；capability_version/encoder_version varchar64!；immutable_payload jsonb!；pre_text/post_text text!；state varchar32!；created_at/updated_at! | UNIQUE(producer,event_id)防重复内部派发；外部消息号可能因原生操作复用，按(venue,environment,sender_account,external_message_id,external_operation_sequence,target_type,target_id)约束操作；是否适用须P1-G验证 |
| `venue_send_attempts` | attempt_id PK；message_id FK!；attempt_no integer!；state varchar32!；session_id varchar256；session_epoch varchar64；fix_sequence bigint；started_at/completed_at timestamptz；error_type/detail text；raw_record_ref varchar128 | UNIQUE(message_id,attempt_no)；发送意图先持久再外发；FIX序号须带会话及代次，不能裸序号关联 |
| `venue_receipts` | receipt_id PK；message_id FK可空；attempt_id可空；venue/environment!；external_message_id/operation_sequence可空；routing_type/routing_id可空；client_quote_ref可空；application_code/error_type/raw_text可空；raw_record_ref varchar128；raw_payload jsonb!；received_at!；association_state varchar32!；report_publish_state varchar32! | 不能UNIQUE(message_id)，因为有多目标、多条目、迟到及不同阶段回报。未关联回报单独核查；索引外部关联键、message_id及待发布状态 |

现有`qt_received_messages`继续保存收到的原始FIX及结构化字段；本轮不替换它。出站FIX引用对应不可变发送档案，回执可指向已有原始接收档案；是否已有U29入该表需实施核查，未覆盖时由venue_receipts.raw_payload保留实际报文，不伪造receiveId。

原publish回执文件作为迁移输入/历史查询兼容来源，不直接删除。新增内部路径使用上述状态存储和异步流程；既有publish API若改接新引擎，必须保留原信封/等待语义并单独回归，不能顺手让旧调用方只收到ACCEPTED。

### 9.5 P2订单和执行表（本期不创建）

| 表 | 关键正式字段 | 约束 |
|---|---|---|
| `execution_orders` | order_id PK；negotiation_id；negotiated_quote_id/terms_revision；owner；venue/environment/account；revision；order_state；accepted_request_id；pending_command_id；order_qty/cum_qty/leaves_qty numeric(24,8)；quantity_unit；terms_snapshot jsonb；created_at/updated_at | 数量非负；不能通用CHECK(order_qty=cum_qty+leaves_qty)，撤销/到期时等式未必成立；约束按状态机计算 |
| `execution_order_requests` | order_request_id PK；order_id FK；command_id UNIQUE；request_type；cl_ord_id/orig_cl_ord_id/external_order_id；proposed_terms jsonb；state；created_at/resolved_at | 外部ClOrdID在Venue约定作用域唯一；保留被拒请求，accepted_request_id仅指已接受版本 |
| `executions` | execution_id PK；execution_revision bigint；report_kind；order_id可空；quote_refs jsonb；venue/environment/account_scope；external_exec_id；execution_type；security_id/side/price_basis/yield_basis；price/last_qty；unit/currency；executed_at；original_execution_id；quantity_state/receipt_id；pt_state/trade_id；evidence_ref；revision | 外部执行按能力规定唯一键幂等；更正有新事件和原执行引用。索引未完成数量/PT交接，不用trade_id为空推断未成交 |

PT主单、双方腿、确认意见、历史、operation及outbox沿用二期PT方案，不新增一套QuoteSvr成交表。外部执行的独立事实与PT内部处理状态分开查询。

### 9.6 原子性、恢复与索引验证

EMS本地事务：输入去重处理结果＋对象/版本＋命令结果＋待发事件一起提交。Qt适配器本地事务：内部输入身份＋PREPARED消息一起提交；回执/传输状态＋待发报告一起提交。跨服务依赖通过同ID重放和回执推进，不使用跨库外键或长事务。

正常运行的数据从内存变更批直接推送；恢复时后台按未完成状态、分片及时间索引分页加载。先加载未决对象与去重工作集，再开放对应分片；历史表不做全量扫描。创建索引、回填或恢复SQL使用明确的恢复超时，不落入普通8秒查询限制；迁移完成和恢复READY分别记录。

代表性检索：history按owner/日期游标；quote.get按主键及版本；trace先取有限对象/命令ID，再分批读来源；未完成重试按state+updated_at。任意文本contains另行选择全文/专用索引，不承诺B-tree优化所有模糊查询。必须测执行计划和真实数据量，不能仅以“有索引”认定性能达标。

## 10. 可观察性、权限与运行配置

同一业务链携带traceId、commandId、aggregateId/revision、messageId、venue/environment、发送STC用户名/姓名、发送QT账号及目标标识。原始字段日志沿用用户约定，不新增自作主张的遮蔽；远端工作记录不保存凭据或完整敏感日志。

关键事件固定日志键：RFQ_ACCEPTED、VENUE_SEND_STARTED、VENUE_ACK、BUSINESS_EFFECT_CONFIRMED、RESULT_UNKNOWN、RECOVERY_READY、QUEUE_BACKPRESSURE；记录耗时分段和结果范围。只在状态变化记录摘要，全文在指定原始档案存一份并关联，不每层重复展开正文。

指标：受理/最终回执P50/P95/P99、每Venue发送速率、在途/UNKNOWN数量与最长年龄、待提交字节、队列深度、重复命令拦截、未关联回执、PT/数量追平水位、补拉次数、活跃对象数和GC后存活堆。日志和指标异步，不加入全局锁。

配置建议归入既有Jenkins/ATS配置体系：Venue能力档案、发送限速、队列字节预算、回执超时、查询/恢复SQL超时、缓存容量、终态保留期。PRL/生产账号目录及凭据严格分环境；本稿不复制AppKey，也不另设部署手工补文件步骤。未决状态不能因配置的终态TTL到期被清掉。

## 11. 测试、迁移与交付计划

### 11.1 黑盒回归与状态矩阵

| 编号 | 场景 | 重点断言 |
|---|---|---|
| R01 | 正常文本询价及本地关闭 | 对象/命令正确；关闭不撤外部报价 |
| R02 | 主动报价与对手回价 | 无Inquiry也可协商；新价关联正确 |
| R03 | 一段多券、双边、无价/无量文本 | QuoteSet完整；未知字段不编造；不多发 |
| R04 | 正式整批撤价 | 精确作用原批次，等待业务证据 |
| R05 | 只支持整批却请求单项撤价 | 明确拒绝，无扩大范围发送 |
| R06 | 正式改价成功/拒绝/未知 | 原有效版本与拟改版本不混淆 |
| R07 | 到期仍有在途操作 | 停新请求但继续处理迟到回报 |
| R08 | 多对手部分失败 | 独立状态，批量返回按输入顺序 |
| R09 | 同券同方向多轮报价 | 稳定身份与版本，无按券粗去重吞掉改价 |
| R10 | 接受旧版本/过期版本 | 状态校验拒绝，不自动替换目标 |
| R11 | 无执行权限却发ACCEPT | 明确不支持，不发送成交动作 |
| R12 | 同requestId重试与内容冲突 | 复用原结果或明确冲突，不重复外发 |
| R13 | 持久化前/后断开客户端 | 受理含义准确，同ID可核查 |
| R14 | 已有待决撤改又提交 | 按D5规则处理，无相互覆盖 |
| R15 | U29成功/部分/拒绝 | 逐目标/条目保留；成功范围不扩大 |
| R16 | 发送前后崩溃窗口 | PREPARED可恢复；可能已发送的保持未知 |
| R17 | 迟到/重复/未关联回执 | 不重复业务效果，不误配另一次操作 |
| R18 | 断线重连/会话序号重置 | 会话恢复不变成重发一笔新交易 |
| R19 | 快照期间持续变化和缺口补拉 | 固定快照水位与后续流接续 |
| R20 | 权限撤回、多会话、多用户 | 无越权数据及错误游标混用 |
| R21 | 日切/重启恢复 | 活跃/UNKNOWN/待决记录保留 |
| R22 | DB慢、Venue慢、队列满 | 无关分片推进；未受理与已受理责任清楚 |
| R23 | 客户报价→原文→上行关联 | 精确/候选分开，不能匹配错原始消息 |
| R24 | 本方回显、群多副本、Parser派生 | 不改变现行忽略、去重和创建语义 |
| R25 | 撤单途中部分/全部成交 | 数量和撤单结果准确 |
| R26 | 改单被拒后再改 | 引用最近被接受的请求版本 |
| R27 | 重复执行和迟到New | 不重复扣量，不回退已成状态 |
| R28 | 多Venue同时接受共享量 | OMS统一约束，无超额承诺被静默忽略 |
| R29 | PROPOSED交PT | 沿用二期双方确认，不自动当EXECUTED |
| R30 | 外部EXECUTED、PT暂不可用 | 执行事实保留、交接幂等 |
| R31 | OMS扣量/回执丢失 | 同操作查回，不能重复扣量 |
| R32 | 成交更正/撤销 | 记录修正链，与Quote REF分开 |

全部为待执行验收计划，不是本轮通过测试。P1至少覆盖R01—R03、R07—R09、R12—R24；R04—R06及真实QT撤改证据是P1-G门槛；P2增加余下执行/成交用例。

### 11.2 实施顺序

1. 用户确认D1—D7，冻结P1合同；同步前端需要新增的字段和状态展示，旧页面不改语义。
2. 建现有publish、QT下行/Parser、客户报价与视图的真实黑盒基线。优先保留外部入口，用新内部路径逐步替换，不重写整个QtIntake。
3. 实现领域对象/状态转换、命令幂等及数据库迁移；小范围内部shadow核对，不向QT重复发送。
4. 以独立测试账号验证TEXT真实发送、U29、来源关联、查询/推送和重启。对P1-G分别核对QT真实状态及原报价关联，不能只看本地返回成功。
5. 单用户低负载后按授权逐级并发，分别测“客户端收到最终更新”与“数据库追平”，并检查慢依赖隔离、未决数量及跨日堆增长。
6. 发布前核对迁移与恢复、当前main及QA基线、增量Python脚本、前端接入说明和未验范围。未过真实链路的功能保持未验/未开放，不作为已验收上线。

### 11.3 回退和兼容

首期新功能用独立开关；关闭阻止新命令，但继续处理已受理命令/回执/核查。不能切换后丢掉已发命令。数据库采用向后兼容加表/列；旧程序不能承担新表中的未完成责任，回退前必须清点并转交，不能仅回滚Jar。

旧publish入口及历史文件保留查询/幂等兼容；只有业务语义和协议回归通过后才共用新引擎。现有sources、qt_received_messages、QuoteSvr去重和Parser模式不随本功能改动。

## 12. 扩展到正式交易和其他Venue

新增Venue须提供：能力档案、身份/账户解析、命令编码、回报标准化、外部ID作用域、查询/重放规则、错误与未知结果处理、测试样本。实现类不能只接收任意文本；它必须显式声明支持RequestQuote、SendQuote、AmendQuote、CancelQuote、RespondToQuote、SubmitOrder等哪些业务命令。

同一个AcceptQuote在协商型Venue可映射QuoteResponse，在订单型Venue可映射引用原报价的下单；领域保留被接受报价版本和执行因果。适配器的映射不改变“请求不等于成交”的公共规则。FIX标准仅提供范式，QT/IDEAL的可用实现以各自契约为准。

多服务节点按Negotiation/Order所有权分片，事件携带分片代次和因果；转移所有权先恢复未决状态，再接收新写。FIX会话自身要求的发送顺序在适配器局部保证，不能演化成整个QuoteSvr的全局锁。

群广播扩展保留QuoteSet和Transport目标类型GROUP；群参与者不是预先确定的成交对手。收到可确认身份的回复后建立双边Negotiation并关联原QuoteSet，不能把全群共享一个可执行订单。跨券一揽子成交、部分接受、组合撤单和交易日跨夜有效性作为独立能力，不默认从批量发文本获得。

## 13. 本轮评审需确认的取舍

| 编号 | 建议 | 影响/替代选择 |
|---|---|---|
| D1 报价承诺 | P1默认为NEGOTIABLE，不开放自动点价执行 | 若要FIRM，必须同时定义数量预留、对手接受及撤价竞态，不能只换枚举 |
| D2 TEXT原生撤改 | 保留为首期P1-G验收目标；能力未证实不开放 | 若QT不能做，用户决定允许文字通知或暂缓；不自动降级 |
| D3 外部成交数量衔接 | 先保存外部真实Execution；quantityState独立，数量确认后沿已有EXECUTED合同交PT | 如需PT立即看到外部成交、数量仍待核查，需要显式扩展现有PT合同；不能重复扣量或隐去事实 |
| D4 新接口受理 | 异步持久化完成后回ACCEPTED_DURABLE，QT结果另行推送 | 增加受理等待但不占业务线程；若改内存受理需明确崩溃丢失责任。旧接口不变 |
| D5 在途撤改 | 同一目标已有未决撤改时拒绝新的依赖撤改，返回原commandId | 也可排队或支持Venue请求链；需追加顺序/超时语义，不隐式实现 |
| D6 首期目标粒度 | 新业务入口一明确对手一条命令；多人由批量工具展开 | 提高回执/幂等清晰度，可能增加消息数；底层旧接口多目标能力仍保留 |
| D7 故障边界 | 阻止新增外发，优先保存既有回执；无法保存时明确告警并保留UNKNOWN待核查 | 如要求任何存储故障均不丢证据，必须补独立可靠日志/供应商回放并验证，不能靠无限内存缓存 |

另需明确CRM关联为必填还是可后补：建议询价允许目录已验证的对手先发送，保留匹配状态；正式成交在PT按既有规则补足身份。该建议不意味着允许绕过发送权限或错用对手账号。

## 14. 本轮实际完成和证据

本轮完成设计文档及静态图、接口JSON示例和结构对应检查。没有注册新接口、建表、改产品/客户端代码、启动服务或连接QT；测试清单均未执行。文档状态为待用户评审，不能作为已验收源码发布。

源码依据沿[研究稿22份文件证据](assets/fix-stc-domain-20261226/source-evidence.json)。本轮补查QTradePublisher U29处理、QTradePublishMessage、现有原始接收表及12/14 PT合同，确认18217关联尚未实现、旧publish等待方式不能直接满足新异步设计、PT已存在PROPOSED/EXECUTED区分。未核实的QT原生TEXT撤改及STC RFQ服务完整实现继续明确列为缺口。

标准依据使用研究稿已核对的[FIX Pre-Trade](https://www.fixtrading.org/wp-content/uploads/download-manager-files/FIX-Latest-as-of-EP284-PreTrade.pdf)、[订单状态矩阵](https://www.fixtrading.org/wp-content/uploads/download-manager-files/FIX-Latest-as-of-EP284-Order-State-Changes.pdf)及[Session Layer](https://www.fixtrading.org/wp-content/uploads/download-manager-files/FIX_Session_Layer_June_2020.pdf)。本文状态名、topic和表是FICC提案，不宣称它们是FIX原字段，也不将STC私有枚举直接透传给外部Venue。
