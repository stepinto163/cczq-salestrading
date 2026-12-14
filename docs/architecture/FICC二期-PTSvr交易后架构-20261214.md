# FICC 二期 · 独立 PTSvr 交易后架构

2026-12-14 · 设计评审稿 · [架构图 PNG](FICC二期-PTSvr交易后架构-20261214.png) · [可编辑 SVG](FICC二期-PTSvr交易后架构-20261214.svg)

**核心分工**　交易员从行情发起成交，QuoteSvr 内的 EMS 调用撮合引擎，按具体报价生成执行回报。独立的 PT 服务收到回报后，统一管理成交主单与双方明细、编辑、双方确认、待办通知、状态广播、变更历史和 IBOR。报价余量仍由 OMS 唯一维护。

本稿以用户提出的 PT 拆分和“GR 是生产在用的货币中介模式”为依据。建议逻辑名 PTSvr、注册名 `FiccPTSvr`、工程名 `cgws-app-salestrading-ptsvr`。同事客户端 `STC.Common/Api/ApiConsts.cs:602–610` 已将 `PTSvr` 用于既有 STC 服务，分开注册可避免同环境同名服务混接。命名与下述新协议均为建议，尚未编码或部署。

![QuoteSvr 的撮合执行、独立交易后服务与客户端和 IBOR 的交互](FICC二期-PTSvr交易后架构-20261214.png)

## 1. 对已有二期设计的修订

本方案调整[QuoteSvr 内部图下半部分](QuoteSvr-内部架构与二期撮合-20261213.md)以及[协议 Draft01](../design/FICC二期接口协议-评审稿-Draft01-20261212.md)第 5、7、9.5、10 节的归属。原稿保留用于对照。

| 业务 | 拆分后唯一责任方 | 边界 |
|---|---|---|
| 报价、可用量、预留和扣减 | QuoteSvr / OMS | 按券校验版本及数量，提供幂等回执。PT 不写 quotes 表 |
| 价格簿与深度 | QuoteSvr / PMS | 撮合读取带版本的价格簿并复用已有算价，不用客户端聚合行充当成交对象 |
| 选择对手、分配数量、签发执行回报 | QuoteSvr / EMS 与 Matching Engine | 人工指定、辅助撮合、授权自动 Cross。保留执行事实，不维护第二套确认状态 |
| 成交管理与后续操作 | FiccPTSvr | 主单、双方腿、确认意见、变更版本、历史、组合、手工补录和权限 |
| 成交待办及推送 | FiccPTSvr | 生成、关闭、已读和授权推送均归 PT。NotificationSvr 继续负责报价提醒及意向匹配，避免重复发待办 |
| 发送 IBOR 和回执核对 | FiccPTSvr 内的 IBOR 适配器 | 发送状态独立于成交状态，按指定成交版本发送。首期保留授权用户主动发起 |
| 模糊意向 | [IntentSvr](IntentSvr-架构与技术路线-20261213.md) | 提供意向和筛选范围，不以意向命中或两边有价代替交易授权 |

## 2. 生产 GR 的借鉴点

### 2.1 实际入口与处理链

核对 IDBPro 的 `sc-app-stc-ptsvr-rel_idbpro_1.10.1.2.zip` 和 `sc-app-stc-rel_idbpro_1.10.1.2.zip`。下表相对路径均取源码包，Java 路径从 `src/main/java/sc/app/stc/` 开始。生产使用 GR 由用户确认。源码 `control/PTSvr/streamCfg.ini` 也是 `ExecOrderMode=GR`，Salt 从环境变量模板取值，未读取生产机器的最终配置。

| 步骤 | 代码位置与事实 | FICC 采用方式 |
|---|---|---|
| 接收 EMS | `control/PTSvr/streams.xml` 注册 `EMSInputStream`。`common/stream/EMSInputStream.java:147–158` 订阅 `STC_EMS_ExecutionReport2`，共享库 `utils/Consts.java` 定义为 `stc.ems.e.**`。GR 调用 `ExecOrderFacade.addER` | PT 异步订阅 EMS 回报，增加持久补拉和执行编号去重。沿用 FICC 命名空间 |
| 进入成交业务 | `gr/manager/exec/ExecOrderFacade.java:55–81,98–155` 对允许进入的回报按 securityID 排队，映射为 DTO 后进入 `handle`，按 execid 串行处理 | 按券分配由 EMS 完成，PT 以成交编号约束写顺序。不同成交可并行 |
| 接收用户修改 | `gr/handler/ExecOrderUpdateHandler.java:47–60` 校验登录、ExecID 和 CommandType，预授权后同样进入 `ExecOrderFacade.handle` | 多个明确的客户端动作共用一套校验与状态机，外部字段按动作白名单接收 |
| 分派动作 | `gr/manager/exec/ExecOrderManagerFactory.java:12–19` 按桥、流程、普通动作选处理器。`gr/enums/CommandType.java` 含改价 2、改量 3、A 确认/拒绝 24/25、B 确认 26、B 部分确认 27、B 拒绝 28 | 复用流程与普通编辑分离的思路。货币中介过桥、角色码、部分确认权限不直接移植 |
| 状态与历史 | `gr/manager/exec/FlowExecOrderManager.java:69–146` 区分手录、外部来源、B 确认、A 确认及自动确认分支。`ExecOrderResource.java` 有保存变更流水与发布调用 | 独立保存双方意见和意见所对应的条款版本。成交、流水、待办和待发事件同事务提交 |
| 按人广播 | `gr/publish/MessageManager.java` 分发给发布器。`RealTimeExecOrderPublisher.java:203–209` 按 userId 生成 `stc.pt.gr.exec.report.<userId>` 并异步投递 | 先按参与方和权限裁剪，再按用户和会话路由发增量。禁止全量广播后仅靠客户端隐藏 |

**交易模式要分三层。** `ExecOrderMode=GR/PT` 选择处理路径。人工、辅助和自动 Cross 决定如何产生执行回报。双方是否要逐一确认由业务授权决定。GR 存在自动确认分支，不能据此推断 FICC 的自动撮合已获得自动确认授权。

### 2.2 Topic 和 Handler 对照

接口依据为两份 `control/PTSvr/resourceCfg.ini` 的 handlerList、topic 与 class，并核对了对应代码。GR 与 PT 入口可以同时登记，实际执行仍受模式、来源、身份和状态约束。

| 功能 | IDBPro GR 实际入口 | 本地 STC PT 对照 |
|---|---|---|
| 新建、补录 | `execOrderSave` → `ExecOrderSaveHandler` | `ptExecOrderSave` → `PtExecOrderSaveHandler` |
| 修改 | `execOrderUpdate` → `ExecOrderUpdateHandler`，由 CommandType 区分确认和编辑 | `ptExecOrderUpdate` → `PtExecOrderUpdateHandler` |
| 批量修改 | `execOrderBatchUpdate` → `ExecOrderBatchUpdateHandler` | `ptExecOrderBatchUpdate` → `PtExecOrderBatchUpdateHandler` |
| 当前记录 | `execOrderQuery` → `ExecOrderQueryHandler` | `ptExecOrderQuery` → `PtExecOrderQueryHandler` |
| 历史与流水 | `execOrderHistQuery` → `ExecOrderHistQueryHandler`、`execOrderMvtQuery` → `ExecOrderMvtQueryHandler` | `ptExecOrderMvtQuery` → `PtExecOrderMvtQueryHandler` |
| 补充同步 | `execOrderSync` → `ExecOrderSyncHandler` | 启动时 `initTTbookPtExecOrder` 查询 EMS 差异 |
| 推送 | `stc.pt.gr.exec.report.<userId>` | `stc.pt.peo.<venue>.<username>.<quantid>.<securityid>` |
| 外发 | GR 有多个发布器，渠道各自处理 | 本地 `stc.pt.execOrderSend` → `PtExecOrderSendHandler`。IDBPro 包内 PT 同名处理器配置为 `ptExecOrderSend` |

本地 STC 对照为 `sc-app-stc-ptsvr`，分支 `rel_2.14.1`、提交 `7b80b5d`。`common/stream/EMSInputStream.java:57–66,142–156` 订阅执行回报后按 execID 调用 `OrderProcessor.process`。`pt/util/OrderProcessor.java:182–187` 有成交保存、推送和流水记录。同事客户端 `STC.Common/Handler/PT/PTHandler.cs` 可核对列表、发送、保存、更新和订阅前缀。两份参考工程的发送处理器都不能直接当作本项目已具备 IBOR 接口的证据。

## 3. 交易模式及确认规则

| 来源 | EMS 交给 PT 的内容 | PT 的处理 |
|---|---|---|
| 人工点选他人报价 | 具体对手报价、双方、数量和条款，要求确认 | 默认沿用 Draft01。发起人提交即记录本人同意，对手确认后才可成交 |
| 系统辅助 Cross | 交易员采纳的撮合方案 | 未采纳仅为建议。若由系统代两方发起且没有有效授权，双方都须确认 |
| 自动 Cross | 带双方授权依据、策略版本和具体分配的执行回报 | 只对批准的自动确认范围免人工操作。涉及任一未授权侧不能跳过确认。自动模式建议初始关闭 |
| 本人自成交 | 显式 SELF，两腿等量，引用本人报价一次 | 保留原直接确认规则，仍需数量成功。一主单两腿，不重复扣量 |
| 手工补录 | 不经过撮合，客户端直接向 PT 提交 | 按原草案整批原子、逐行单腿，不关联报价、不扣量，保留来源和审核轨迹 |

**执行回报的语义必须显式区分。** 建议 `reportKind=PROPOSED` 表示尚待确认的撮合结果，`EXECUTED` 只用于已有不可撤销执行事实的回报，必须携带权威执行凭证和已记账的数量回执。后者由 PT 幂等登记，不能再次扣量或允许当作待确认撤销。内部自动 Cross 首版也可以走 PROPOSED 加授权自动确认，保持单一处理流程。

**双方确认绑定条件版本。** `revision` 表示可见记录的版本，`termsVersion` 只在有实质影响的条款修改时递增。保存双方各自的意见、操作者、时间、授权凭据引用和对应条款版本。只允许本人编辑本人腿。改量、交易日、清算条件及影响双方承诺的价格变更必须重新判定确认，不能继承旧版本的同意。普通备注修改保留流水，沿用确认。确认和取消针对相同版本竞争时只允许一个成功。

**已成交后改量** 建议按更正申请处理。原成交在更正成功前继续有效，数量按新旧差额调整。已发 IBOR 或外部结果不明时禁止覆盖原记录，待外部撤改规则定义。已成交撤销、拒绝后的终态及对手部分确认尚需定稿。

## 4. FICC 的 Topic 与 Handler 提案

以下为新增或修订的协议，均未在正式环境注册。保留 Draft01 的业务主题，客户端须连同目标服务一起调整。成交列表与操作直接经 GW 访问 PT，避免 QuoteSvr 代理全部交易后请求。

| 目标 | Topic | 建议 Handler 或订阅者 |
|---|---|---|
| QuoteSvr | `ficc.trade.create` | `TradeExecutionHandler` 受理按报价发起的执行请求，调用 EMS。返回操作回执，PT 落单前不能报告已成交 |
| FiccPTSvr | `ficc.trade.recognize`、`ficc.trade.manual.create` | `TradeRecognizeHandler`、`ManualTradeCreateHandler`，补录与识别 |
| FiccPTSvr | `ficc.trade.confirm`、`ficc.trade.cancel`、`ficc.trade.update` | `TradeConfirmHandler`、`TradeCancelHandler`、`TradeUpdateHandler`，统一进入 `TradeFacade` |
| FiccPTSvr | `ficc.trade.get`、`ficc.trade.history.query` | `TradeGetHandler`、`TradeHistoryHandler`，主单及事件明细 |
| FiccPTSvr | `ficc.trade.stream.open`、`ficc.trade.view.open/query/close` | `TradeStreamHandler`、`TradeViewHandler`，按会话推送 `ficc.trade.report.<route>` |
| FiccPTSvr | `ficc.trade.package.create/unpackage/get` | `TradePackageHandler` |
| QuoteSvr → CRMSvr | `ficc.base.query/get` → `stc.crm.search/get` | 复用客户目录。PT 按正式 ID 校验机构和交易员关系及成交腿权限 |
| QuoteSvr | `ficc.quote.dictionary.query`、`ficc.price.dictionary.query` | 复用报价类型、收益率类型与清算速度。手工录入仅允许 T+0、T+1 |
| FiccPTSvr | `ficc.workflow.stream.open`、`ficc.workflow.view.open/query/close`、`ficc.workflow.read` | `TradeWorkflowHandler`。从原 Notification 方案移入，已读与处理完成分开 |
| FiccPTSvr | `ficc.trade.ibor.push`、`ficc.trade.ibor.query` | `TradeIborPushHandler`、`TradeIborQueryHandler` |
| 原写入服务 | `ficc.trade.operation.get` | `TradeOperationHandler`。原始 create 的执行回执查 QuoteSvr，其他交易后操作查 PT。客户端保存 operation 所属服务与请求号 |

### 服务间协议

| 方向 | 建议主题 | 消息处理 |
|---|---|---|
| EMS → PT | `ficc.execution.internal.reports` | `ExecutionReportInputStream` 消费与去重，按执行号关联成交 |
| PT → EMS | `ficc.execution.internal.reports.query` | `ExecutionReportQueryHandler` 按来源、流代次、连续水位补拉。超出保留期须对账 |
| PT → EMS | `ficc.execution.internal.receipts` | `ExecutionReceiptInputStream` 接收落单结果，回传 executionId、tradeId、revision。重放返回原映射 |
| PT → QuoteSvr / OMS | `ficc.quote.internal.quantity.apply`、`ficc.quote.internal.quantity.query` | `QuoteQuantityHandler` 处理预留、调整、确认扣减、释放和结果核查，禁止客户端调用 |
| PT → 授权下游 | `ficc.trade.internal.snapshot.open/page/close`、`ficc.trade.internal.events`、`ficc.trade.internal.events.query` | 仅供授权下游同步销交自身的成交。RecommendSvr 从 IB 获取全渠道成交，不订阅本流 |

斜杠为同前缀主题简写。回报示例为拟议的单笔他人报价成交。这里 A 只发起请求，B 提供精确报价，不能自动关联 A 名下的其他报价。

```json
{
  "source": "QuoteSvr",
  "epoch": "E1",
  "sequence": "187",
  "eventId": "EV-187",
  "executionId": "EX-1001",
  "executionRevision": "1",
  "clientRequestId": "R-1001",
  "reportKind": "PROPOSED",
  "strategy": "MANUAL",
  "confirmationPolicy": "RECIPIENT_REQUIRED",
  "securityId": "EXAMPLE.IB",
  "initiatorUserId": "A",
  "recipientUserId": "B",
  "quoteRefs": [{"quoteId":"Q-B","revision":"8","side":"2"}],
  "quantity": "600",
  "quantityUnit": "WAN",
  "tradeDate": "2026-12-14",
  "settlementDays": 1,
  "legs": [
    {"ownerUserId":"A","side":"1","priceType":"CLEAN_PRICE","price":"100.00"},
    {"ownerUserId":"B","side":"2","priceType":"CLEAN_PRICE","price":"100.00"}
  ]
}
```

示例券码和编号仅解释关系，净价沿用 Draft01 的 CLEAN_PRICE。源身份和参与方由可信服务解析。客户端不能指定任意用户代签。一个执行结果分配给多个对手时，每个分配单独使用 executionId，以 parentExecutionId 串联。不同对手独立确认，整组全成或全撤的模式须另行设计。

## 5. 拆服务之后怎样避免重复扣量

原 Draft01 假设成交和报价可以同库原子提交。两个独立服务需要明确新的成功边界。建议采用**持久预留、按单推进、结果可查询**的方案，替代两次普通远程写入。以下是待评审的跨服务流程。

1. **可靠交接。** EMS 持久保存执行回报与待发事件。PT 在同一事务内登记收件、执行与成交映射、待确认主单、双方腿、流水、待办和待发回执。按 `source + executionId` 唯一，按 `executionRevision` 处理新旧版本。切主后流代次变化不产生新的成交身份。重复事件同内容返回原结果，冲突隔离核对。
2. **待确认。** 建议普通待确认单暂不占量。多笔待确认可能引用同一余量，最后确认必须重新校验。若产品要求发起即锁量，预留需前移并补充撤销、到期、换日和未决恢复规则。两种规则不能同时生效。
3. **确认互斥。** PT 校验角色、条款版本及双方意见，原子登记执行中的确认操作。该单不能同时完成撤销、再次确认或修改同一版本。未进入执行时，取消成功只能关闭待办，不扣报价量。
4. **OMS 预留。** PT 后台投递持久数量命令。同一成交版本使用稳定的操作编号，OMS 按券对所有关联报价一次校验、一次预留，任何一条失败则全部失败。可用量立即排除有效预留。存在未决预留时，相关改量、撤销和换日必须参加同一顺序校验。OMS 重启先恢复未决预留再开放写入。
5. **提交与回复。** PT 持久记录提交决定，再请求 OMS 将预留转为已成交量。OMS 对同一编号重复提交返回原回执。PT 拿到持久成功回执后，在本地事务中完成 `CONFIRMED`、历史、关闭待办及待发事件，才向客户端返回成交成功。执行期间由 Operation 表达 RUNNING，不让客户端误以为已经成功。
6. **故障恢复。** 未作提交决定时，明确拒绝或中止须按原编号释放已有预留。决定提交后不能因超时反向释放。OMS 已扣量而 PT 未收回执时，按原编号查结果或重发，不另起成交。无法核实时保持处理中并告警，禁止重复占量、自动解锁或推 IBOR。跨服务短暂不一致可见，需用在途标识和对账任务收敛。

| 操作案例 | 2,000 万报价的可用量 | 应有结果 |
|---|---:|---|
| 发起 600 万，对手未确认 | 2,000 | 按建议暂不占量，待办可见 |
| 最终确认已预留，OMS 尚未完成扣减 | 1,400 | 预留 600，成交尚未成功 |
| OMS 完成，PT 重启后重新核对成功 | 1,400 | 同一成交记 600 一次，预留转已成交 |
| 回报和确认各重放一次 | 1,400 | 同一主单、同一扣量回执 |
| 获准将 600 更正为 400 | 1,600 | 仅返还差额 200，两条关联报价各按同一主单调整一次 |

**线程与恢复**　EMS 按券有序，PT 按成交有序，跨成交组合操作须按固定顺序校验全部成员。业务线程只做内存决策与有界入队。数据库、事件输出、IBOR 和日志由隔离的后台任务处理，完成后按版本回投。满队列明确拒绝未受理请求，持久接收的命令保留恢复责任。不能持锁等待远端调用，也不能依赖一次 DPS 推送完成服务交接。

## 6. 广播、通知与 IBOR

- **成交状态**　PT 对已提交的成交版本产生事件。授权用户收到自身可见的主单和明细，权限撤回时清除旧投影。客户端依序接收，有缺口则补拉或重开。报价和成交分别有自己的版本，不能相互替代。
- **确认待办**　每次需要一方决定时创建待办，按成交、条款版本、接收人和类型去重。已读只更新阅读时间。确认、取消或条款失效后关闭旧待办。过期页面提交重新校验。报价提醒的 Summary 不混入成交待办数。
- **外部推送**　只允许对已确认且无在途更正的指定版本创建 IBOR 任务。持久保存不可变快照、instructionKey 和回执。相同版本重复操作复用任务，超时记 UNKNOWN 并按原键核查。业务拒绝不自动撤销内部成交。正式外部契约、重提和撤改仍需联调。

## 7. 评审与验证顺序

1. 先定双方确认规则。建议人工点价采用“发起即本人同意、接收人确认”，系统建议无授权时双方分别确认。明确是否需要 GR 式部分确认、拒绝与重新协商。
2. 再定待确认占量、已撤报价能否确认，以及多对手逐笔成交还是全组原子成交。以上示例按待确认不占量、最终重新校验和逐笔分配设计。
3. 第一条验收链路用两真实账号，从点击精确报价到 PT 建单、对方确认、OMS 扣量、双方同版更新、待办关闭和 IBOR 测试回执。同步检查同一来源重放、同单确认取消竞争、两个订单争用余量、按人可见性、断流补拉和两服务分别重启。
4. 待人工路径可用后再开放辅助撮合。自动 Cross 需另行确认授权、价格、数量、失败处置及审计规则。

**验证范围**　本次为参考源码和配置核对、架构图及接口设计。未对 GR 生产现场抓包，未启动参考服务，未实现 FICC 的 PT、撮合及数量协议，未执行端到端或生产部署。

## 成交目录与权限

成交发起、接收确认、行内编辑和补录均使用 CRM 与 CFETS 两套独立目录。四字段均可空，换机构清空原交易员。非空值按正式 ID 验证后保存名称快照。目录不可用时允许留空，已填但无法核验的值不得保存。成交权限由 PT 复核，客户信息不从报价、平台账号或另一腿自动补填。

CFETS 正式目录、渠道与中介主数据仍需确认。中介使用正式机构 ID。报价发起方和报价方式暂按规格说明书取只读来源快照，原型的可编辑选项留待产品确认。详见[接口评审稿](../design/FICC二期接口协议-评审稿-Draft01-20261212.md)第 5 节。
