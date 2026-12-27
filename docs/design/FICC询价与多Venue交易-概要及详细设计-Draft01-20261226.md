# FICC询价与多Venue交易：概要设计与详细设计

**Draft 01 · 2026-12-26 · 供产品与技术共同评审**

**评审更正：本稿暂停作为开发依据。** 用户要求先研究FIX/STC，按领域对象及状态机重新建立协议基础；本稿的通用Instruction与preview/submit主线未获认可。后续以[FIX与STC交易模型研究：领域对象与状态机](FIX与STC交易模型研究-领域对象与状态机-20261226.md)继续讨论，本文保留供追溯，不能作为已批准接口或表结构实施。

本稿把QT上行询价放在FICC场外交易体系内设计。QT是第一家外部Venue，第一阶段使用文本发送；后续沿同一业务模型扩展改价、撤价、点价、成交及其他Venue。

**状态说明：** 本稿是设计，不是已实现协议或数据库迁移。用户已确认多Venue方向；标记“建议”的实现方式及第12章待决项尚待评审。本轮不改产品代码、不部署、不发送QT消息。源码核查基线为本地主目录main `c845cb39`。已有客户端协议保持原语义；新功能需要前端同事按新增接口接入，不等于现有客户端自动具备新页面。

配套提供[离线阅读版](FICC询价与多Venue交易-概要及详细设计-Draft01-20261226.html)。阅读建议：先看第1—4章和第12章，再看第5—9章详细合同。

## 1. 产品定义与分期

### 1.1 要解决的问题

交易员从行情、客户报价或推荐结果出发，向明确的对手询价或发出本方报价；之后能查清发给谁、发了什么、对方网络是否受理、是否改价/撤价，以及最终关联哪笔成交。客户原始报价、本方对外报价、协议消息和成交不能混成一条记录。

**核心定义：业务动作是主线，消息是载体。** 普通文字商谈也可以保存，但不能因为正文出现“成交”就自动成立成交，或因为发送“ref”成功就宣称原报价已经撤销。

### 1.2 入口与业务口径

| 场景 | 用户选择 | 服务端需要确认 | 结果 |
|---|---|---|---|
| 从客户报价询价 | 具体quoteId及一侧、原对手 | 来源权限、当前版本、真实对手与可用Venue身份 | 关联来源的询价指令；不自动改客户报价 |
| 主动报价 | 本方报价或人工正文、明确接收人 | 本方发送权限、条款及目标 | 本方对外报价记录、逐目标状态 |
| 普通推荐发送 | 当前有效报价和推荐联系人 | 推荐证据、来源版本、所选目标 | 正文可逐人不同，逐人核对回执 |
| 客户意向推荐回复 | 一条客户需求及匹配的报价 | 需求客户是收件人，推荐行只是内容来源 | 多笔内容发给该客户，不发给报价来源方 |
| 群发送/回复 | 明确原群或指定群 | 群发送权限、真实群地址 | 群投递记录；不将群当作成交对手 |
| 改价/撤价 | 原对外报价或发送记录及范围 | 版本、对象、Venue能力、作用范围 | 独立动作和回执，不覆盖原发送事实 |
| 点价/成交（后续） | 可执行报价版本、方向、数量 | 执行模式、确认/数量规则 | 执行指令及PT成交流程 |

产品V2-033建议单笔询价默认反转被点击侧、普通推荐保留报价方向。这是**预览模板规则**，最终发送用户确认的文本；不能在发送适配器再次反转。无法明确结构化的文本可留作商谈或指示性报价，不填造假的价格/数量，也不直接进入自动执行。

### 1.3 本期与未来的边界

| 阶段 | 范围 | 启用条件 |
|---|---|---|
| A：本次询价首期 | 目标查询、预览、QT文本发送、来源/CRM关联、逐目标状态、记录查询和追踪、明确未发出的取消 | 本稿核心接口和状态边界确认，真实端到端验收 |
| A中的待决部分 | 文本REF通知、正式撤改、群发送范围 | 明确“通知”和“交易生效”的区别，核实QT能力后逐项开启 |
| B：交易闭环 | 原生改/撤、点价、确认、执行回报、PT成交及数量协调 | 供应商能力、权限、数量和确认规则定稿 |
| C：多Venue | IDEAL等适配、跨Venue报价关联和交易路由 | 新通道契约测试及风险口径确认；本稿不承诺IDEAL当前接口能力 |

第一步就保存稳定内部ID、来源、目标、版本和外部引用。第一步不实现完整自动撮合、跨Venue最优路由或自动成交策略，也不迁移全部旧报价到新模型。

## 2. 概要架构与服务职责

![总体架构：前端、业务域、适配器及外部网络](assets/venue-inquiry-draft01/architecture.svg)

图中实线是首期拟实现的调用/事件关系，虚线为后续扩展；“现有服务＋新增模块”不代表新增模块已经存在。

### 2.1 前后端定位

| 层/服务 | 状态与职责 | 调用或输出 | 不负责 |
|---|---|---|---|
| 客户端（同事维护） | 发起入口、编辑预览、确认目标/正文、列表与明细、状态展示 | GW上的新增execution接口及订阅 | 不决定真实权限、幂等、QT原报价关联或成交是否成立 |
| GW/登录 | 身份、请求路由、订阅路由、异步应答传输 | 转交QuoteSvr等实际服务 | 不等待交易业务在线程内完成、不保存订单状态 |
| QuoteSvr / OMS | 现有报价、版本、可用量，未来预留/扣减 | 同进程有序命令与结果事件 | 不让每个Venue单独维护可花费的余额 |
| QuoteSvr / EMS新增模块 | 预览、交易指令、协商、对外报价、权限及业务状态 | 发Venue命令，收标准回执；将执行结果交PT | 不直接编码FIX，不把文本回执当成交 |
| QuoteSvr / PMS、VMS | 现有行情；新增上行业务视图投影 | 各自流/视图输出 | 不为上行记录重新全量计算行情 |
| QtIntakeSvr / QT适配模块 | 现有FIX连接；新增异步派发、传输尝试、回执标准化 | U41/U29及经过核实的其他协议 | 不拥有报价量、正式成交或其他Venue业务 |
| CRMSvr、STC用户及QT目录 | 机构/联系人、内部用户、本方/对手Venue身份 | 后台取数及版本化内存快照 | 不在报价热路径同步回源；各类ID不混用 |
| FiccBaseSvr / CalSvr | 券资料及需要时的算价 | 现有后台引用/异步计算流程 | 不因文本发送强制全量算价 |
| RecommendSvr / IntentSvr | 推荐证据、客户意向及归属 | 给EMS提供引用和校验结果 | 不再分别建立第二套外发状态机 |
| ParserSvr | 原有下行文本解析；可选的预览辅助 | 返回候选结构化结果 | 不决定收件人，不覆盖用户最终确认文本，不确认成交 |
| NotificationSvr | 既有报价提醒 | 消费正常报价变化 | 不承担本功能可靠执行回执的唯一存储或补偿 |
| FiccPTSvr（后续二期） | 成交事实、确认、更正、IB适配 | 接执行回报，向OMS协调数量 | 不通过U29判断成交，不直接改Quote表 |

**部署建议：** 首期EMS模块放QuoteSvr，QT适配继续在QtIntakeSvr，复用同一FIX会话。模块与进程分离考虑，不为抽象Venue立即新建微服务。未来可按业务键将EMS分片迁出；外部接口和对象标识不随部署位置改变。

### 2.2 模块间通信

业务计算用类型化命令/事件；同进程用有界队列，跨进程复用DPS。可靠外发命令和回执通过各所有者的持久事件表恢复，正常路径由提交完成事件驱动，不逐条“写任务表后轮询读出再计算”。

| 方向 | 内容 | 方式/顺序 |
|---|---|---|
| 客户端→EMS | 预览、提交、撤改、查询 | GW请求，异步完成应答；不占接入线程等待外部I/O |
| EMS↔OMS | 来源版本检查、后续数量操作 | 按券有序；历史资料异步准备完成后进入对应券队列 |
| EMS→QT适配 | 固定目标、正文、动作、效果、截止时间 | 持久命令＋DPS；至少一次投递，适配器按deliveryId幂等 |
| QT适配→EMS | 逐目标受理/拒绝/未知、外部业务事件 | 持久事件＋DPS；按对象版本处理重复/乱序 |
| EMS→客户端 | 指令及目标状态变化 | 新execution流；不复用旧报价事件号 |
| 下行QT→Parser→Quote | 现有报价接收 | 保留回显忽略、群路由、去重、人工确认规则 |
| EMS→PT→OMS | 后续执行/成交及数量协调 | 复用二期设计，不跨服务大事务、不跨服务持锁 |

## 3. 领域模型、标识与状态

### 3.1 对象关系

![指令、目标、报价明细、传输与来源关系](assets/venue-inquiry-draft01/data-model.svg)

| 对象/ID | 含义 | 关系与生命周期 |
|---|---|---|
| requestId | 一次RPC跟踪编号 | 不是持久业务去重键 |
| clientRequestId | 客户端提交的幂等键 | 在环境＋用户＋本方账号内唯一；同键不同动作/内容拒绝 |
| instructionId | 一次业务或管理指令 | 新增、改价、撤价各一个；管理重试引用原业务指令和投递，不新建对外报价 |
| targetId | 该动作的一个发送目标 | 一个目标可含多只券；本稿中不当跨指令永久联系人ID |
| itemId | 某目标下的一条业务明细 | 明确报价时保存条款；纯商谈可以没有明细 |
| negotiationId | FICC内部双方协商 | 可包含多次指令；群投递本身不生成虚假双边协商 |
| venueQuoteId | 对外报价实例 | 对应目标、条款版本及可用外部报价引用；首期未结构化不强行创建 |
| deliveryId / attemptId | 逻辑投递/一次实际尝试 | 同逻辑投递可有核准重试；重发身份由通道协议决定 |
| eventId / traceId | 不可变事件/相关链路 | 事件独立编号；trace可关联多动作，不能代替外键 |
| quoteId / sourceMessageId | 现有正式报价/原文来源 | 保留原ID与语义，分别关联客户来源和本方报价 |
| tradeId | PT成交单 | 有成交依据才创建，不以发送消息ID代替 |

内部新ID使用雪花，API以字符串传输；版本、sequence同样为十进制字符串。内容指纹只用于检测幂等载荷冲突，不生成业务ID。示例短ID仅为可读性，不是正式编号格式。

内部`negotiationId`与QT的`18033`分别保存为内部ID和外部引用。QT `117=-10000`不可当有效原报价ID；18004是本方接收身份，不是对手。18058等对手地址作为供应商标识保存，通过合法目录映射关联CRM，不进行解密或反推。

### 3.2 方向与来源

结构化条款按报价方视角保存Bid/Ofr，并明确`partyRole=OWN/COUNTERPARTY`；点价请求另给本方买卖动作。价格同时保存`quoteType`和`yieldType`，沿用现有枚举，不根据数值大小推断净价或收益率。

来源关系显式标记`CUSTOMER_SOURCE`、`OWN_QUOTE`、`RECOMMENDED_QUOTE`、`INTENT_SOURCE`。回复客户报价不表示本方拥有客户报价，也不获得撤销它的权限。机构、交易员、地址及显示名保存发送时快照；后续CRM更名不改写历史。

### 3.3 三层状态

| 层 | 状态草案 | 说明 |
|---|---|---|
| 指令处理 | ACCEPTED、RUNNING、COMPLETED、PARTIAL、FAILED、CANCELLED | COMPLETED表示约定效果的流程完成，不必然等于成交 |
| 目标传输 | QUEUED、DISPATCHING、AWAITING_ACK、VENUE_ACCEPTED、REJECTED、UNKNOWN、SKIPPED、CANCELLED_BEFORE_SEND | 目标级事实；父记录汇总不能掩盖部分失败或未知 |
| 对外报价/协商 | NOT_CONFIRMED、WORKING、AMEND_PENDING、WITHDRAW_PENDING、WITHDRAWN、EXPIRED、PART_FILLED、FILLED | 原生能力/可信证据满足才推进；文本首期多数状态保持NOT_CONFIRMED |

`effect=NOTICE_ONLY`只证明沟通通知；`effect=NATIVE`才请求平台原生业务动作。效果在预览时明确，不根据运行失败静默降级。

**重要转换：** 超时进入UNKNOWN，不转REJECTED；迟到可信回执可以将UNKNOWN核实为受理/拒绝，事件追加保存。原发送与后续撤价指令分别记录。原生撤价确认不能被较早的新增ACK覆盖；文本REF成功不设置WITHDRAWN。报价的日内到期也不能靠本地零点直接证明外部已经撤销。

## 4. 主流程与调用时序

![发送、受理与回执时序](assets/venue-inquiry-draft01/send-sequence.svg)

### 4.1 预览与提交

1. 客户端选来源和目标，请求预览。EMS异步准备CRM/目录或历史资料；可用快照内核对权限和来源版本。冷数据准备未完成时明确返回`PREPARING`，不假装可发送。
2. 服务端生成不可变预览：用户、环境、本方账号、目标地址、正文、来源版本、能力版本、效果、有效期。建议有效期120秒，属于可配置候选值。缓存有容量/TTL；预览不发送。
3. 用户修改正文或目标后重新预览，提交只引用预览及选定目标。服务端校验最终版本；同幂等键先查既有结果，不能因旧预览过期使已成功受理的重试变成新动作。
4. EMS按业务键接纳，在后台事务中保存指令、目标、明细、来源和待派发事件；建议提交完成后才异步返回`ACCEPTED`。这是一项新增接口的持久受理合同，不改变旧quote.create的成功语义。
5. 异步派发前检查指令期限、授权及指定的来源版本。来源已经改变则SKIPPED并说明，不悄悄替换价格；已完成原发送的REF则引用原发送快照，不因当前来源已变而禁止追溯。
6. QT适配器幂等接收deliveryId，保存逻辑投递和固定正文；后台限流发送，记录尝试及线序，再处理U29/Reject。
7. 回执先由适配器可靠记录，再事件通知EMS；EMS更新逐目标状态及持久业务事件，VMS按用户推送，前端更新对应行。响应丢失或断线后按幂等键查询，不重新生成发送动作。

**派发检查的时间边界：** 首期建议以EMS将任务授权交给适配器时为版本校验点，适配器发送前再次检查截止时间及撤销标志。不能承诺检查后到实际外发之间来源绝不变化；若要求来源变化立刻取消所有在途外发，需要额外版本栅栏协议，列入待决项，不用同步锁跨进程保证。

### 4.2 多券、多目标、部分成功

一次提交两只券给甲乙两人：保存1条instruction、2条target、4条item。甲乙各有自己的最终正文和状态；每条item关联对应来源，不复制上游报价ID作为内部ID。

首期建议**一个target一次逻辑投递**，便于隔离失败、正文编辑和REF范围。未来可将相同正文/账号/期限的多个target合成一次U41多Routing；数据库delivery_targets关系已支持。合批是传输优化，不能合并业务状态。该建议受QT请求额度限制，不能承诺百人瞬时发完。

如果用户任意修改合并文本，无法证明某条报价对应哪个片段，item仍可作来源关联，但`fragmentVerified=false`。此时不允许自动生成“部分REF”；可以在用户明确选整条消息并确认效果后处理，不能扩大原请求范围。

### 4.3 改价、撤价及取消未发送任务

| 操作 | 原对象 | 处理 |
|---|---|---|
| 取消尚未派发 | 原instruction/target | 独立cancelPending命令，适配器确认未越过发送边界后才显示取消成功 |
| 文字REF | 原target或已验证片段 | 新WITHDRAW指令、NOTICE_ONLY、固定原目标/正文；不开启前能力为不可用 |
| 原生撤价 | 原venueQuote及版本/外部ID | 新WITHDRAW指令、NATIVE；等业务确认，不修改历史发送记录 |
| 原生改价 | 原venueQuote及版本、新条款 | 新AMEND指令；区分请求版本与外部生效版本，拒绝时旧版仍有效 |

正在发送或结果未知时不能把“取消任务”报成“肯定没发出”。取消与派发按deliveryId序列化；撤价依赖原发布结果时等待明确结果或进入需核查状态，不让UNKNOWN自动触发另一份报价。

### 4.4 下行回复、点价与成交（后续）

下行FIX仍按当前规则入账、路由和Parser处理。本方回显可作为传输证据，但仍不创建对手待确认报价。只有可靠外部关联或用户明确确认，才能把回复绑到内部协商；“同人、同券、时间接近”仅为候选。

后续TAKE引用对外报价版本和数量；EMS按约定执行模式取得回报，PT管理成交和确认，OMS管理数量。文本“成交”是候选；权威原生执行回报是事实。外部已成交但本地资料缺失时，保留事实并标记待对账，不能丢回报或再次执行。跨Venue共挂的占量、预留、部分成交和撤价竞争规则必须单独定稿。

## 5. 前后端接口设计

### 5.1 通用合同

全部新增主题为**草案**，路由到QuoteSvr新增EMS模块。复用GW认证和`Code/Msg/Data/requestId`结构。用户、环境及允许的本方账号以服务端认证/配置为准，客户端只选择被授权的accountRef。

- 时间为ISO 8601带时区，数据库用timestamptz；日期查询按上海日边界转换为半开区间。金额、价格、数量用十进制字符串；禁止浮点数承担交易金额。
- `requestId`每次RPC不同；`clientRequestId`业务重试保持不变。修改了正文/目标必须重新预览及使用新提交键。
- 新接口错误使用既有外层错误码机制＋`Data.reasonCode`机器可读原因；具体数值码在实施时登记，不与当前1007/1009等冲突。正常业务拒绝不能返回“成功但隐藏失败”。
- 单次目标数/正文上限由capabilities返回；数据库字段长度不是QT协议上限。首期文本上限按当前编码器约束，不接受原型4000字承诺。

### 5.2 主题清单

| 主题 | 关键输入 | 关键输出及作用 |
|---|---|---|
| `ficc.execution.capabilities.query` | venueId、accountRef可选 | 动作/效果、目标类型、限长/额度、能力版本、在线及目录新鲜度 |
| `ficc.execution.recipients.query` | venueId、accountRef、关键词或sourceQuoteId、接收模式、pageNumber/pageSize | 有权限的目标候选、CRM/地址快照、selectionToken、歧义/准备状态 |
| `ficc.execution.preview` | action、purpose、accountRef、sources、targets及text、requestedEffect | previewId/revision/expiresAt、目标/内容/明细、问题、可发送性 |
| `ficc.execution.submit` | clientRequestId、accountRef、previewId/revision、选定previewTargetIds | instructionId、逐目标ID、持久受理状态；不表示QT成功 |
| `ficc.execution.get` | instructionId或clientRequestId＋accountRef | 当前指令、目标、明细、状态与allowedActions |
| `ficc.execution.query` | 日期、目标/券/状态过滤、pageNumber/pageSize、可选queryId | 历史页、总数、summary、查询请求代次 |
| `ficc.execution.events.query` | instructionId、pageNumber、pageSize | 该指令不可变审计明细；不当客户端stream补帧接口 |
| `ficc.execution.cancelPending` | clientRequestId、instructionId、targetIds、expectedRevision | 操作受理及逐目标结果；仅取消未发送任务 |
| `ficc.execution.retry` | clientRequestId、targetId、expectedRevision | 明确未受理的原目标重试；不修改内容，未知不直接重试 |
| `ficc.execution.reconcile` | targetId、expectedRevision、认定结果、证据类型/引用/说明 | 追加核查操作及新状态；权限独立、不可无依据改成功 |
| `ficc.execution.stream.open` | requestId | sessionId、streamId、pushTopic、sequence |
| `ficc.execution.view.open/query/close` | viewId、filter、pageSize；query带viewRevision | 当前页及增量状态、summary；复用既有流/视图习惯 |

改价、撤价、点价均通过preview(action)→submit，不另造一组withdraw业务域。既有`ficc.quote.refer`仍是站内正式报价Refer；二期拟议`ficc.trade.create`是指定报价执行兼容入口，进入同一EMS。既有`ficc.qtrade.quote.publish`保留原最终回执语义，不直接改成入队成功。

### 5.3 能力响应示例（首期仅示意）

```json
{
  "Code": "0000", "Msg": "成功", "requestId": "R-CAP-1",
  "Data": {
    "venueId": "QT", "environment": "PRL", "accountRef": "VA-1",
    "capabilityVersion": "1", "connectionState": "ONLINE",
    "actions": [
      {"action": "RFQ", "format": "TEXT", "effect": "NOTICE_ONLY", "available": true},
      {"action": "WITHDRAW", "effect": "NATIVE", "available": false, "reasonCode": "NOT_VERIFIED"}
    ],
    "limits": {"maxTargetsPerSubmit": 100, "maxPreTextCharacters": 300, "maxPostTextCharacters": 300},
    "directoryState": "READY", "directoryVersion": "25"
  }
}
```

100是建议的应用批量上限，不是QT协议承诺。pre/post上限沿当前编码实现，最终适配器逐字段校验；前端不能将两个300简单理解为任意600字符原文可无损直发。断线仅表示暂不可派发，不改变某动作协议层是否支持。

### 5.4 询价预览与提交示例

预览请求（来源是客户Ofr，用户已确认下面的询价正文）：

```json
{
  "requestId": "R-PV-1", "venueId": "QT", "accountRef": "VA-1",
  "action": "RFQ", "purpose": "SOURCE_REPLY", "requestedEffect": "NOTICE_ONLY",
  "sources": [{"role": "CUSTOMER_SOURCE", "quoteId": "Q-C1", "revision": "3"}],
  "targets": [{
    "clientTargetKey": "T1", "selectionToken": "SEL-1",
    "content": {"format": "TEXT", "text": "bid 102602177.IB 2.00 2000"}
  }]
}
```

响应主要字段：

```json
{
  "Code": "0000", "Msg": "成功", "requestId": "R-PV-1",
  "Data": {
    "previewId": "PV-1", "revision": "1", "state": "READY",
    "expiresAt": "2026-12-26T10:02:00+08:00", "canSubmit": true,
    "targets": [{
      "previewTargetId": "PVT-1", "clientTargetKey": "T1", "targetType": "PERSON",
      "institutionId": "CRM-I1", "institutionName": "示例机构",
      "contactId": "CRM-C1", "contactName": "示例交易员",
      "effect": "NOTICE_ONLY", "text": "bid 102602177.IB 2.00 2000",
      "contentHash": "示例内容指纹", "issues": [], "allowed": true
    }]
  }
}
```

selectionToken由服务端绑定用户、环境、账号和目标候选，不允许前端用展示名/任意QT号替换已确认身份。客户端编辑正文后重新preview；提交不携带可偷偷替换的正文或收件地址：

```json
{
  "requestId": "R-SUB-1", "clientRequestId": "CLIENT-CMD-1", "accountRef": "VA-1",
  "previewId": "PV-1", "expectedPreviewRevision": "1",
  "previewTargetIds": ["PVT-1"]
}
```

```json
{
  "Code": "0000", "Msg": "指令已持久受理", "requestId": "R-SUB-1",
  "Data": {
    "instructionId": "VI-1", "traceId": "TR-1", "revision": "1",
    "operationState": "ACCEPTED",
    "targets": [{"targetId": "VT-1", "clientTargetKey": "T1", "deliveryState": "QUEUED", "effect": "NOTICE_ONLY"}]
  }
}
```

accountRef必须与预览绑定且属于当前用户，用于预览过期/重启后的幂等查询，不授权切换发送账号。只有整个选定集合通过受理校验才接受本次submit，避免用户不知道到底入队哪些目标；**发送之后**允许逐目标成功/失败。预览可展示部分目标不可发，用户选择其余目标重新确认。此原子受理边界是建议，见第12章。

### 5.5 撤价预览示例

```json
{
  "requestId": "R-REF-PV", "venueId": "QT", "accountRef": "VA-1",
  "action": "WITHDRAW", "requestedEffect": "NOTICE_ONLY",
  "original": {
    "instructionId": "VI-1", "targetId": "VT-1", "expectedTargetRevision": "4",
    "scope": "WHOLE_TARGET", "itemIds": []
  }
}
```

服务端从原投递冻结目标和原文生成预览，不接受另传收件人。`scope=ITEMS`仅在片段经验证且通道规则允许时可用；否则返回`SCOPE_NOT_SUPPORTED`。如果选择NATIVE而不可用，返回`ACTION_NOT_SUPPORTED`，不偷偷改成NOTICE_ONLY。本示例只有在用户确认文字REF范围后才能启用。

### 5.6 查询、分页和计数

`query/view.open`过滤字段建议：startDate/endDate、venueId、action、purpose、institutionText、contactText、securityId、deliveryStates、sourceQuoteId。账户权限由服务端固定为本人，不允许通过ownerUserId绕过。推荐默认上海当日、30条/页、最大200条；日期跨度不硬截断，历史查询走独立只读池。

列表基准行为：**一行是一个target**，items可展开；可提供item投影满足产品“报价×收件人”展示，但必须携带同一targetId/deliveryId，禁止一行一次重复发送。建议summary为`instructionCount/targetCount/itemCount/acceptedTargetCount/unknownTargetCount`，不把条数、收件人数和报价笔数混称“发送成功数”。最终页面行粒度待确认。

排序用`sort_time DESC,target_id DESC`；sort_time首发后取首次实际发送时间，否则取提交时间，保留毫秒。建议每次历史页请求在独立读取任务的短事务内取得本页及总数一致结果；queryId绑定过滤及请求代次，**不承诺多次翻页处于同一个数据库历史时点**。期间有新记录或未决状态变化可触发列表重新查询，不靠长期事务冻结全历史。今日实时View可因新状态调整位置，返回viewRevision，前端不套用旧页响应；如果产品要求跨页严格不移位，须另评审有界查询快照，不能把它当现成能力。

### 5.7 推送与重新连接

新域`execution`复用既有风格：stream.open→订阅pushTopic并缓存帧→view.open安装快照及sequence屏障→应用后续帧。sequence按登录会话＋域分配，不按全系统也不按每个View；对象revision和内部事件分区sequence各有用途。

```json
{
  "Code": "0000", "Msg": "成功", "kind": "UPDATE",
  "streamId": "ES-1", "sequence": "12",
  "views": [{"viewId": "OUT-1", "viewRevision": "1", "reloadRequired": true}],
  "instructions": [{"instructionId": "VI-1", "revision": "2", "operationState": "COMPLETED"}],
  "targets": [{"targetId": "VT-1", "revision": "2", "deliveryState": "VENUE_ACCEPTED", "effect": "NOTICE_ONLY"}]
}
```

顶层保持Code/Msg/kind/streamId/sequence习惯，不另包Data；`instructions/targets`为新增域集合。首期对页成员/排序变化可发reloadRequired并由前端合并刷新；仅状态变化可按targetId合并。序号缺口、streamId改变或1007时重建流/视图；未完成提交仍按clientRequestId持久查询。审计events.query不是逐帧补消息。

### 5.8 错误与前端操作资格

| reasonCode | 用户应看到的含义 | 是否可直接重试 |
|---|---|---|
| PREVIEW_EXPIRED / SOURCE_CHANGED | 预览过期或来源已变化，请重新核对 | 重新预览，不重复旧内容提交 |
| RECIPIENT_AMBIGUOUS / DIRECTORY_NOT_READY | 目标不唯一或目录未准备好 | 修正/等待准备；不任取同机构联系人 |
| ACTION_NOT_SUPPORTED / SCOPE_NOT_SUPPORTED | 当前通道或范围不可用 | 不降级为其他动作 |
| IDEMPOTENCY_CONFLICT | 同一提交键对应不同内容 | 纠正调用，不当网络重试 |
| CAPACITY_EXCEEDED / STORAGE_UNAVAILABLE | 新任务未受理或尚需查结果 | 按clientRequestId先查，不能假定没入队 |
| DELIVERY_UNKNOWN | 可能已被对端接收，需核查 | 不自动重发 |
| PERMISSION_DENIED / REVISION_CONFLICT | 无权操作或旧版本操作 | 重新读取/确认 |

每条目标返回allowedActions和不可用原因，由后端决定按钮资格。reconcile建议需要专门权限、证据引用及说明；只能认定传输受理结果，不能手工把文本变成正式成交。所有操作追加审计，原回执不覆盖。

cancelPending/retry/reconcile也必须支持幂等查询：建议复用指令主表，以`CANCEL_PENDING/RETRY_DELIVERY/RECONCILE_DELIVERY`管理动作保存，引用originalInstructionId及targetId，返回自己的instructionId。它们不是新的报价/协商；RETRY仍沿原deliveryId追加获准尝试，原业务指令及正文不重建。管理动作无需发送预览，但须保存服务端冻结的原对象版本及对账证据；重复管理请求按同一clientRequestId返回原结果。

## 6. 服务间接口与适配合同

以下主题均是新增草案；客户端不可直接调用内部接口。部署必须验证服务身份，不以普通登录账号冒充内部Token。

| 主题/事件 | 所有者 | 合同 |
|---|---|---|
| `ficc.venue.internal.capabilities.query` | 适配服务 | 提供该环境/账号能力与目录版本；EMS后台维护快照 |
| `ficc.venue.internal.delivery.submit` | QT适配 | 同deliveryId同内容重放原结果；冲突拒绝；持久接受后回执 |
| `ficc.venue.internal.delivery.cancelPending` | QT适配 | 与发送按deliveryId有序竞争，仅未发出可取消 |
| `ficc.venue.internal.delivery.get` | QT适配 | 查逻辑投递、尝试及已知回执；重启/未知核查 |
| `ficc.venue.internal.events` | QT适配 | 持久化待投递事件、至少一次；按eventId幂等，未完成投递后台重试 |
| EMS执行回报→PT | EMS/PT后续 | 按二期接口设计定义PROPOSED/EXECUTED，不将U29作为EXECUTED |

内部delivery命令至少包含：`schemaVersion,deliveryId,instructionId,targetIds,venueId,environment,accountRef,action,effect,orderingKey,expectedVersion,expiresAt,confirmedContent,recipientSnapshots,sourceRefs,traceId,causationId`。批量合并必须每个routing保留targetId映射；不能仅靠数组位置匹配回执。

标准事件至少包含：`eventId,eventType,aggregateId,aggregateVersion,partition,generation,sequence,occurredAt,receivedAt,deliveryId,targetId,attemptId,externalRefs,payload,traceId,causationId`。回执发生时间与本地接收时间分别存储；外部时间不可作为严格消息顺序。

消费者按eventId幂等处理，结果或待办保存成功后确认投递完成；未完成项后台重试。恢复时按对象核查未决动作，不能靠“最后快照正确”丢掉中间执行事实。具体内部可靠投递机制另行评审，不要求客户端参与。

## 7. 数据库详细结构

### 7.1 存储规则

新增表使用当前配置的FICC业务schema，**不硬编码ficc_salestrading3或sales_trading，不写STC/DM/IBOR**。下表是逻辑字段字典，可空标记“是”；未特别注明均非空。每个数据库所有者独立事务，不建立跨服务物理外键；同服务父子表可用FK，但不能级联删除审计记录。

公共约定：ID为`varchar(64)`；用户/业务外部标识按既有长度或`varchar(128/256)`；revision用bigint；时间timestamptz；结构化价量numeric(24,8)；可检索字段正式列，JSONB仅用于冻结快照/供应商扩展。文本正文用text，输入仍按通道限长。表名尚未创建。

### 7.2 EMS：`venue_instructions` 指令主表

| 字段 | 类型 | 可空 | 说明 |
|---|---|---|---|
| instruction_id | varchar(64), PK | 否 | 内部指令编号 |
| environment / venue_id / account_ref | varchar(32/32/64) | 否 | 环境、Venue、本方授权账号引用 |
| owner_user_id / operator_user_id | varchar(128) | 否 | 归属人与实际操作者；不由客户端任填 |
| owner_name_snapshot | varchar(256) | 否 | 提交时显示名 |
| client_request_id | varchar(128) | 否 | 客户端幂等键 |
| request_fingerprint | varchar(128) | 否 | 规范业务载荷指纹；不包含每次RPC requestId |
| action / purpose / effect | varchar(32) | 否 | 业务动作、入口、效果 |
| original_instruction_id | varchar(64) | 是 | 撤改指令引用原指令 |
| depends_on_instruction_id | varchar(64) | 是 | 尚待结果的前置指令；不是用全局时间排序猜依赖 |
| preview_id / preview_revision | varchar(64) / bigint | 是 | 外发业务提交必填；管理指令可空，受理后不依赖缓存存在 |
| management_context | jsonb | 是 | 管理动作的原targetId/版本、核查结论和证据；业务外发为空 |
| operation_state / revision | varchar(32) / bigint | 否 | 指令状态和乐观版本 |
| trace_id | varchar(64) | 否 | 跨链路跟踪 |
| policy_snapshot / capability_snapshot | jsonb | 否 | 当时策略及通道能力，允许空对象但不得伪造已核实能力 |
| created_at / updated_at / expires_at | timestamptz | 否 | 创建、更新、截止派发时间 |

唯一约束：`(environment,owner_user_id,account_ref,client_request_id)`，动作变化也属于冲突。索引：`(owner_user_id,created_at DESC,instruction_id DESC)`；按运行状态的恢复索引只覆盖非终态。幂等持久命中由独立异步准备流程核查，不每次在热路径同步查历史。

### 7.3 EMS：`venue_instruction_targets` 逐目标记录

| 字段 | 类型 | 可空 | 说明 |
|---|---|---|---|
| target_id / instruction_id | varchar(64), PK / FK | 否 | 目标记录及父指令 |
| ordinal / client_target_key | integer / varchar(128) | 否 | 输入次序及客户端相关键 |
| owner_user_id / venue_id | varchar(128/32) | 否 | 授权和列表检索投影 |
| target_type / address_type / target_address | varchar(32/32/256) | 否 | PERSON/GROUP、明文/供应商地址等、真实路由地址 |
| crm_institution_id / crm_contact_id | varchar(128) | 是 | 内部CRM关联；是否允许缺失发送见待决项 |
| institution_name_snapshot / contact_name_snapshot | varchar(256) | 是 | 当时名称，未匹配不冒充成功 |
| directory_version / recipient_snapshot | varchar(64) / jsonb | 否 | 身份解析依据及原始供应商地址类型 |
| negotiation_id / original_target_id | varchar(64) | 是 | 内部双边协商、撤改引用原目标 |
| original_target_revision / action_scope | bigint / varchar(32) | 是 | 撤改时核对的原版本及WHOLE_TARGET/ITEMS范围 |
| original_item_ids / business_action_key | jsonb / varchar(128) | 是 | 所选原明细及撤价业务去重键；不是新报价ID |
| content_format / confirmed_text / content_fingerprint | varchar(32) / text / varchar(128) | 否 | 最终人工确认内容，受理后不可改写 |
| delivery_id | varchar(64) | 否 | 稳定逻辑投递引用，创建后不因重试换ID |
| delivery_state / business_state / effect | varchar(32) | 否 | 传输、业务及效果分别保存 |
| revision / latest_error_code / latest_error_message | bigint / varchar(64) / text | 后两项是 | 当前投影；完整历史在事件表 |
| created_at / updated_at / sort_time | timestamptz | 否 | 查询时间投影；sort_time只在首次发送时转换 |
| first_sent_at / acknowledged_at | timestamptz | 是 | 无发送时不填假时间 |

约束：`UNIQUE(instruction_id,ordinal)`及`UNIQUE(instruction_id,client_target_key)`，相同确认集合内重复真实目标由预览拒绝。对撤价按原目标、原报价/正文版本、效果和规范范围生成business_action_key，建立非空`UNIQUE(original_target_id,business_action_key)`，防止换提交键重复REF；该指纹仅用于去重。明确拒绝后的重试沿原业务动作处理，不靠删除约束重新建单。索引：`(owner_user_id,sort_time DESC,target_id DESC)`、`(owner_user_id,delivery_state,sort_time DESC)`、`original_target_id`、`delivery_id`。含中文名称contains检索先按用户/日期缩小范围；如采用pg_trgm需独立迁移与真实执行计划验证，不承诺普通B-tree支持任意包含匹配。

### 7.4 EMS：`venue_instruction_items` 逐券条款

| 字段 | 类型 | 可空 | 说明 |
|---|---|---|---|
| item_id / target_id / ordinal | varchar(64), PK / FK / integer | 否 | 一目标多笔条款，UNIQUE(target_id,ordinal) |
| venue_quote_id / own_quote_id / own_quote_revision | varchar(64) / varchar(64) / bigint | 是 | 对外实例及本方OMS报价，可不关联 |
| security_id / side / party_role | varchar(64/8/32) | 是 | 已明确的券、方向及视角；未知不猜 |
| quote_type / yield_type | varchar(8) | 是 | 既有枚举，行权/到期不混用 |
| price / quantity | numeric(24,8) | 是 | 允许无价/无量询价；可执行指令另行必填校验 |
| quantity_unit / currency | varchar(16/8) | 是 | 不隐式把元和万元混用 |
| trade_date / settlement_date / settl_type | date / date / varchar(16) | 是 | 清算字段，原值不足时不编造 |
| terms_state / firmness | varchar(32) | 否 | STRUCTURED/UNSTRUCTURED、UNKNOWN/INDICATIVE/FIRM等 |
| text_fragment / fragment_verified | text / boolean | 前者是 | 实际正文片段及是否可靠对应；默认false |
| terms_snapshot | jsonb | 否 | 可扩展但不代替上面查询列 |

索引：`(security_id,target_id)`、`own_quote_id`、`venue_quote_id`。纯商谈无条款时可无item；有来源但正文无法安全切分时保存关联，不伪造逐券片段。

### 7.5 EMS：`venue_source_links` 来源明细

| 字段 | 类型 | 可空 | 说明 |
|---|---|---|---|
| link_id / instruction_id / target_id | varchar(64), PK / FK / FK | 否 | 所属指令和目标 |
| item_id | varchar(64) | 是 | 可定位到单券时关联 |
| source_role / source_system / source_ref | varchar(32/32/128) | 否 | 来源类别、系统、原业务键 |
| source_quote_id / source_quote_revision | varchar(64) / bigint | 是 | 当前quotes.id及其版本 |
| source_message_id | varchar(64) | 是 | 当前sources.id，不能用QT协商号替代 |
| raw_receive_id | uuid | 是 | 当前qt_received_messages.receive_id；取得可靠接收关联才填 |
| relation_strength / evidence | varchar(32) / jsonb | 否 | USER_SELECTED、PLATFORM_LINKED、CANDIDATE及证据 |
| created_at | timestamptz | 否 | 建立关系时间 |

索引：source_quote_id、source_message_id、raw_receive_id、`(instruction_id,target_id)`。保留来源快照/关系而不是重复存整个FIX。现有原始报文表是异步档案，可能缺记录；关联为空必须可见，不能假称所有旧报价已经有精确raw_receive_id。新链路需明确传递接收ID，旧数据只补有证据的关系。

### 7.6 EMS：`venue_negotiations` 协商（首期按实际需要创建）

字段：`negotiation_id PK`、environment、venue_id、account_ref、owner_user_id、counterparty_address_type/address、CRM机构/联系人引用及快照、status、revision、created_at/updated_at。均为前述公共类型；CRM引用可空，身份地址不空。索引`(owner_user_id,updated_at DESC)`及对手地址。

仅在可信双方关系或用户明确“继续此协商”时复用；不按“同一个联系人”把所有交易永久并成一个协商。群广播无此行；群内实际对手回复后可建立并关联原广播证据。

### 7.7 EMS：`venue_business_events` 持久事件与待投递记录

字段：`event_id PK`、instruction_id、target_id可空、owner_user_id、aggregate_type/id/version、event_type、partition_id(integer)、generation(varchar64)、sequence(bigint)、schema_version(integer)、occurred_at、persisted_at、trace_id、causation_id、payload(jsonb)、delivery_state、next_attempt_at可空。字段含义分别对应业务对象版本、分区有序位置、事件内容和通知派发状态。

管理指令可以没有自己的外发targets，所操作目标在management_context中引用；查询通过original_instruction_id合并展示管理历史。默认发送列表及其summary不计管理指令，管理指令在详情/审计及get中查询，不把一次重试计成一笔新报价或新发送目标。

约束：`UNIQUE(generation,partition_id,sequence)`；索引`(instruction_id,occurred_at,event_id)`及未投递状态/next_attempt_at。同一业务事务更新对象及写事件，异步发送。多个订阅方确认位置各自保存在consumer_offsets，不能一个delivery_state表示所有消费者都处理完成。该字段只代表本服务广播调度进度。

### 7.8 适配器：投递与回执四表

**`venue_deliveries`**：delivery_id PK、venue_id/environment/account_ref、action/effect、ordering_key、original_delivery_id可空、content_format、confirmed_text、content_fingerprint、state、revision、expires_at、created_at/updated_at、trace_id。保存逻辑命令，内容不可变；索引非终态恢复及ordering_key。相同deliveryId载荷冲突拒绝。

**`venue_delivery_targets`**：主键(delivery_id,target_id)，instruction_id、routing_type、routing_address、recipient_snapshot、result_state、result_code/message可空、updated_at。target_id来自EMS，跨服务仅逻辑引用。首期一条delivery对应一个target；未来一条FIX多Routing不改业务表关系。

**`venue_delivery_attempts`**：attempt_id PK、delivery_id、attempt_no(integer)、state、session_id、session_generation、sender_epoch、external_message_id可空、external_operation_seq可空、fix_sequence可空、dispatch_marked_at、sent_at/finished_at可空、raw_outbound(text)可空、error_code/message可空。UNIQUE(delivery_id,attempt_no)；索引外部消息作用域、session代次＋FIX序号。开始派发前持久记录；未生成完整FIX时raw_outbound为空，不伪造“已发送”。凭据不写入业务正文/扩展字段。

**`venue_delivery_events`**：event_id PK、delivery_id、target_id/attempt_id可空、event_type、aggregate_version、partition_id/generation/sequence、occurred_at/received_at/persisted_at、external_refs(jsonb)、raw_received_id可空、raw_receipt(text)、normalized_result(jsonb)、trace_id。唯一分区位置，按delivery_id/time索引；保留原回执与标准化结果。一个U29可拆成多个目标事件，但原始证据可共享引用，避免重复大正文。

供应商Quote/Message/Negotiation/Execution编号需要反查时，新增**`venue_external_refs`**：ref_id PK、venue_id/environment/account_ref、ref_type、external_scope、external_id、internal_type/internal_id、created_at。唯一约束包含全部作用域及内部ID；同一个外部引用允许关联多个内部明细，不能误设external_id全局唯一。反查索引覆盖外部作用域，结果仍需按类型和版本判定。

### 7.9 通用：`venue_consumer_offsets`

字段：consumer_id、feed_name、generation、partition_id为联合主键；sequence、updated_at非空。每个服务只写自己的消费位置。消费位置与已应用结果在本服务事务内共同提交；重启重放不丢未完成动作。前端streamId/sequence不写到这张表，也不使用它作为全局业务序号。

### 7.10 后续结构：对外报价与成交

`venue_quotes`建议字段：venue_quote_id PK、owner_user_id、negotiation_id/target_id、own_quote_id、security_id、side/party_role、current_terms_version、business_state、working_quantity、filled_quantity、revision、created_at/updated_at。`venue_quote_versions`按(venue_quote_id,terms_version)唯一，保存不可变条款及生效/拒绝依据。这里的数量是外部状态投影，**OMS仍是本方可用量唯一所有者**，不能以此另行扣量。

`venue_execution_reports`建议字段：report_id PK、venue/环境/账号、外部执行作用域/编号、venue_quote_id/instruction_id可空、report_kind、执行条款及数量、evidence、quantity_receipt_id可空、trade_id可空、received_at、reconciliation_state。唯一执行身份按供应商契约确定，无法证明唯一时进入人工核查。PT成交表沿已有二期设计，不再增加qt_trades。

这三张后续表仅定义演进接口，不要求首期创建无用记录；完整执行、更正和数量约束在B阶段设计评审细化。

### 7.11 查询例子与迁移

以下SQL仅说明关联，`<schema>`由部署配置渲染，不能直接执行。它查询一次上行对应的客户报价、来源原文和可用的FIX原始档案：

```sql
SELECT i.instruction_id, t.target_id, t.confirmed_text,
       l.source_role, l.source_quote_id, l.source_quote_revision,
       s.payload AS source_record, r.raw_fix
FROM <schema>.venue_instructions i
JOIN <schema>.venue_instruction_targets t
  ON t.instruction_id = i.instruction_id
LEFT JOIN <schema>.venue_source_links l
  ON l.instruction_id = i.instruction_id AND l.target_id = t.target_id
LEFT JOIN <schema>.sources s ON s.id = l.source_message_id
LEFT JOIN <schema>.qt_received_messages r ON r.receive_id = l.raw_receive_id
WHERE i.instruction_id = :instruction_id
  AND i.owner_user_id = :authenticated_user_id;
```

一条来源可能对应多行结果，不能据SQL行数统计发送次数。没有精确原始接收关联时LEFT JOIN返回空，不能改成按negotiation_id任取一行。

迁移仅新增表/索引和必要的来源引用，不改旧quoteId、sources键或原始报文表生命周期。通过现有部署自动化渲染schema及配置；不在启动时扫描全库回填历史，不以8秒普通SQL预算承载DDL或恢复。设计确认后单独提供版本化DDL与回滚说明，本稿不自动执行建表。

## 8. 并发、持久化、故障恢复

| 状态/任务 | 并行单位 | 处理原则 |
|---|---|---|
| OMS报价与数量 | 券及有依赖操作 | 沿现有队列，不因上行增加全局锁 |
| EMS协商/对外报价 | negotiationId/venueQuoteId；无协商的新指令按instructionId | 同对象严格有序，不同对象并行；跨券允许并行，批量响应按输入次序 |
| 投递生命周期 | deliveryId | 取消/派发/重试有序；不按所有用户共用一把锁 |
| 网络发送 | Venue账号/会话 | 在协议要求处排队及限流，数据库和编码独立异步 |
| 状态推送 | 登录会话＋业务域；各View独立计算 | 只更新受影响用户/记录；不遍历全量业务 |
| 持久化/历史读 | 有界独立执行器 | 相同对象写入顺序受版本校验保护，跨对象批量/并行 |

本稿建议“持久受理后派发”，通过异步应答完成，不在业务线程Future.get/join。内存状态先标处理中，提交完成事件按版本入队后发布；事务失败明确拒绝/失败，不发送尚未持久接纳的新任务。已有报价接入的成功时点不因此改变。

| 故障 | 处理与恢复 |
|---|---|
| 预览时目录刷新失败 | 保留最后成功快照及新鲜度；无有效映射则不可提交，不同步查外网 |
| 受理数据库失败 | 不派发；若客户端响应不明，按原幂等键查结果 |
| EMS已提交、适配器未收到 | 业务待投递事件重放同deliveryId；不新建重复任务 |
| 适配器写“准备发送”后宕机 | 可能未发也可能已发，恢复为UNKNOWN待核查，不能自动当未发送 |
| U29迟到/重复 | 按尝试/目标身份追加证据，幂等更新；原操作状态不会被无关回执覆盖 |
| DB长期不可用/回执队列满 | 暂停新增上行派发、告警；保持已有下行FIX接收规则，不为上行故障主动断FIX。未可靠保存的回执状态不能宣称已落库；依可用FIX档案/外部核查恢复 |
| 前端断线 | 重开固定版本View，按持久指令ID查询；不重发业务 |
| 零点/重启 | 过期未发任务停止派发；未决发送、执行和去重证据按保留策略恢复，不统一清空 |
| 主从切换 | 业务所有权代次＋旧主隔离，单FIX会话单活输出；模糊发送状态核查后推进 |

不能承诺跨外部Venue的exactly-once发送；内部以稳定指令/投递身份、持久回执和幂等推进实现可恢复处理。FIX会话重传与业务主动重试分开，真实对端的PossDup/去重行为须验证。

**有界内存：** 预览按条数及字节预算/TTL；活跃指令仅装载有界工作集，终态归历史；大正文共享一次引用，投影不逐View复制原报文。溢出任务保留数据库并按分页恢复，历史读不挤占派发队列。容量、保留天数、批大小先测再定，不能默认全量加载永久流水。

## 9. 配置、权限与可观测性

新增配置候选：execution.enabled、execution.previewTtlMillis、execution.maxTargetsPerSubmit、execution.queue.maxItems/maxBytes、execution.active.maxItems/maxBytes、execution.history.queryTimeoutMillis；Venue侧单独配置account/environment、动作开关、速率/配额及发送/回执超时。数值依据真实协议和测试确定；未知结果不因缩短超时而自动判失败。

能力变化通过后台刷新原子换快照；改变只影响新预览，已接纳指令保存原能力版本。派发时发现动作被禁用明确暂停/跳过，不将NATIVE改为NOTICE_ONLY。已有会话和凭据沿受管配置引用，不引入第二条同名FIX连接。

关键日志：`INSTRUCTION ACCEPTED`、`TARGET DISPATCHING`、`VENUE ACK/UNKNOWN`、`BUSINESS TRANSITION`、`RECONCILE`。包含traceId、instructionId、targetId、deliveryId、attemptId、本方STC用户名/显示名、Venue及目标标识；原始正文/FIX沿既有日志约定，不在每层重复展开。时间分别统计受理、排队、发送、回执、推送、落库。

监控：在途/未知数、最老未决年龄、各队列条数及字节数、每账号配额、事件补拉缺口、目录新鲜度、重复请求/冲突、原始档案缺失。未知消息不能以“失败重试次数”掩盖，缺映射不能无限留在活跃轮询中。

权限至少分本人查询、发送、撤改本人外发、对账、后续交易确认。群内接收映射、发送账号权限与CRM联系人是不同约束。前端不可通过替换targetId、sourceQuoteId、accountRef获取他人原文或借账号发信；每次操作服务端重新核验对象归属。

## 10. 迁移与兼容计划

1. 固定当前QT publish、下行路由/Parser/去重及Quote协议黑盒基线；保留实际请求、响应与客户端展示证据。
2. 新增Venue中立模型和接口；按适配边界抽取当前编码/回执处理。旧publish走兼容包装，不改既有最终回执合同。
3. 独立开关启用新页面接入，先单对手文本询价，再覆盖多券/多目标；当前客户端未接入时旧功能不受影响。
4. 新增数据库结构只读回旧来源，旧本地publish-receipts如需迁移先单独核对完整性，不自动将不完整旧回执当全新业务台账。
5. 按确认后的REF/更新能力启用动作；后续对接EMS/PT。未验收能力保持关闭，不以UI按钮存在当业务已完成。
6. 回滚关闭新提交入口并保留未决任务查询/接收回执/恢复，不删除新表，不让两个发送器同时处理同一逻辑投递。

## 11. 测试和验收计划

| 类别 | 典型用例 | 必须核对的结果 |
|---|---|---|
| 产品入口 | Bid/Ofr单询、普通推荐、意向回复、群/私聊 | 收件人正确、方向只在预览规则处理一次、正文完全一致 |
| 协议兼容 | 原publish、原quote.create/refer、原下行Parser | 请求/响应语义不变，无额外重复报价 |
| 幂等/部分结果 | 重复点击、相同键不同正文、多目标部分失败 | 一个逻辑动作、逐目标结果，未选目标不发送 |
| 来源和身份 | CRM歧义、目录刷新、旧报价版本、Parser多券 | 不串人、不错绑报价，不假造外部ID |
| REF/改价 | 整条/逐券、原生不支持、部分片段不明 | 不扩大范围，不把文字通知当原生成功 |
| 恢复 | 各持久/发送边界宕机、迟到ACK、重连、跨日 | 不盲重发、不丢未决，不重复扣量或重复成交 |
| 查询/客户端 | 分页并发变化、筛选、旧View响应、流缺口 | 计数口径明确，状态可恢复，旧响应不覆盖新页面 |
| 未来执行 | 点价/撤价竞争、部分成交、重复权威回报 | 原执行事实不丢，数量操作一次，PT关联正确 |
| 性能 | 单人→多目标→多账号/多Venue；慢DB/慢网络 | 无全局锁；慢通道不阻塞其他业务，内存有界 |

真实端到端必须包含：客户端预览/提交→GW→EMS持久受理→QtIntake→真实QT回执与对手可见结果→状态推送/落库；下行回复再经过山证Parser及FICC待确认。模拟只覆盖故障和状态机，不代替真实通道验收；缺依赖明确标记未验。

性能分别报告“客户端收到最后一条状态推送”和“最后一条数据库落库”，另列外部配额排队，不能把2次/秒的QT限流当内部吞吐能力。测试负载、JVM预算和看门狗按项目规则另行授权，本次文档工作未启动任何测试服务。

## 12. 评审待决清单

这些不是阻塞阅读的问题清单；建议讨论时按顺序逐项定，不一次要求全选。

| 编号 | 需要决定什么 | 本稿建议及影响 |
|---|---|---|
| D1 | 首期REF效果 | 原生能力优先核实；若先文字通知，必须明确NOTICE_ONLY，不能宣称已撤价 |
| D2 | 新指令何时返回受理成功 | 建议异步持久完成后返回ACCEPTED；仍不等QT结果，区别于原quote接口 |
| D3 | 首期记录列表按目标还是逐券 | 建议目标主行＋明细展开；若保留产品逐券行，以同target/delivery投影，避免重复发送 |
| D4 | QT地址明确但CRM未关联 | 建议可经用户确认发送并标记未关联；不得替换身份。是否强制完整CRM由产品决定 |
| D5 | 长文本与多目标合批 | 建议首期严格按通道长度且逐目标派发；分段/合批另评审，影响速度及REF范围 |
| D6 | 受理及派发来源版本边界 | 建议提交整体校验，发送逐目标；以授权派发时校验版本，不承诺跨网络强原子取消 |
| D7 | 群发送及群回复首期范围 | 明确是否仅私聊、是否允许回原群；群发布人与群地址不能互换 |
| D8 | 后续点价及成交模式 | 预留时点、可执行报价定义、双方确认、跨Venue共享量及外部权威事实入账另行定稿 |
| D9 | 对账权限/证据/保留周期 | 需明确可认定的传输结果及证据；不允许通过对账把文本变成成交 |

## 13. 依据与当前实现差距

- [产品快照](../../requirement/v2/ficc-platform-snapshot/docs/requirements-v2.md)：V2-033/034/035及成交条款。其原型聊天器和只读页面不证明真实QT能力；4000字、REF生效、历史列表、超量等口径须按本稿评审，不直接继承。
- [多Venue方向稿](FICC多Venue场外交易-业务模型与QT首期边界-20261225.md)、[产品/协议前轮核查](QT上行询价与成交-分层及接口评审-20261225.md)、[二期整体](../architecture/FICC二期整体架构-20261214.md)、[独立PT](../architecture/FICC二期-PTSvr交易后架构-20261214.md)、[二期接口Draft01](FICC二期接口协议-评审稿-Draft01-20261212.md)。
- 当前Qt组件的QTradePublishMessage、QTradePublisher、QTradePublishAuthorization、QtIntakeResource及QTradePublishHandler：已有U41/U29和权限基础，但仍有同步回执等待/文件保存路径，不能将本稿异步架构写成已经具备。
- Common的QTradePublishData、QuoteSource、StreamOpenData；QuoteService当前注册quote.intake.apply/sourceMessage.query等，新execution主题尚未注册。
- QtReceivedMessageJdbcSink当前将receive_id按UUID写入qt_received_messages，保留raw_fix/fix_fields及结构化字段；本稿raw_receive_id沿用UUID，不换成雪花或QT协商号。
- STC EMS的ON/OCHandler、STPStrategy、OrderUtils、EMSInputStream及山证IntentionHandler作为模型参考，具体源码位置见多Venue方向稿；未修改同事源码。

本轮交付是可讨论的设计文档及图，不是接口实现、建表脚本或验收通过版本。评审确认后再冻结首期合同、安排前后端分工及QA测试。
