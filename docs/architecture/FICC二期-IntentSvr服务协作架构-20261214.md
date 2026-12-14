# FICC 二期 · IntentSvr 服务协作架构

2026-12-14 · 设计评审稿 · [高清架构图](FICC二期-IntentSvr服务协作架构-20261214.png) · [可编辑矢量图](FICC二期-IntentSvr服务协作架构-20261214.svg) · [识别引擎与离线学习内部设计](IntentSvr-架构与技术路线-20261213.md)

**IntentSvr 管理交易员的持续意向及其覆盖的债券。** 客户端经 GW 直接调用 IntentSvr。NotificationSvr 汇合意向范围和精确报价，向符合条件的用户发提醒。交易员决定成交时，另行选择具体报价并向 QuoteSvr 发起执行。

![IntentSvr 在 FICC 中的上下游与交易链路](FICC二期-IntentSvr服务协作架构-20261214.png)

图中箭头表示数据从哪里来、交给谁使用，查询请求可能沿相反方向发起。左右两处 STC 表示同一客户端。下半图展开统一债券筛选的四个直接调用方，两处 BondSearchSvr 表示同一逻辑服务。

## 1. 从录入到提醒，各系统如何协作

以交易员 A 录入「收两年内AAA城投」为例。裸 AAA 按债项评级解释。下述为目标流程。

| 步骤 | 交互与责任 | 交易员看到的结果 |
|---|---|---|
| 录入 | STC 经 GW 向 IntentSvr 提交原文。沿用现有登录会话和用户权限，服务端核验归属。客户可空，有客户时从 CRMSvr 取得正式机构、联系人及关联关系 | Bid、剩余期限 ≤ 2 年、债项 AAA、城投。可以检查证据、删改条件 |
| 找券 | 激活录入候选、编辑条件或翻页时，客户端经 GW 调用 BondSearchSvr。仅按可查询债券条件找券，排除方向，空条件不查全市场。勾选只改变确认范围 | 每页 50 只，展示剩余期限、代码、简称、债券库和中债估值，包含无报价债券。无匹配或查询失败仍可确认 |
| 保存 | A 确认后由 IntentSvr 持久保存原文、最终条件、方向、归属和客户，生成业务版本。后台向 BondSearchSvr 取齐完整去重券集，校验后由 IntentSvr 发布范围版本 | 保存结果和圈券进度分别可见。计算中不显示为零只。有效意向跨日保留 |
| 匹配 | NotificationSvr 加载有效范围。交易员 B 的一笔有效 Ofr 由 QuoteSvr 发布，NotificationSvr 校验方向、券、报价有效性、生效边界及 A 的可见权限 | A 收到一条匹配提醒。本人报价、同向报价、已撤销报价均不触发 |
| 推荐 | 用户主动查询时，RecommendSvr 读取授权意向及完整券集，结合 QuoteSvr 报价和 IB 汇集的全渠道成交形成候选与依据 | 查看推荐客户或债券，检查推荐证据。意向不能计入报价或成交次数 |
| 成交 | A 另行选择具体 Ofr 及版本。QuoteSvr 内 EMS 调用撮合引擎，OMS 核验数量。执行回报交给 FiccPTSvr，由 PT 管理双方确认、变更、待办、状态和 IBOR | 点击提醒可进入报价详情。发起成交、确认成交、推送 IBOR 是三个独立业务动作 |

**职责边界**　IntentSvr 保存意向与范围，QuoteSvr 保存精确报价，NotificationSvr 保存匹配提醒与已读状态，FiccPTSvr 保存成交和成交待办。各自以本服务记录为准。IntentSvr 不写报价簿、不占用报价数量、不向 IBOR 发单。识别模型的训练和发布也不修改已确认的意向。

## 2. 客户端访问哪一个服务

下表沿用[二期接口 Draft01](../design/FICC二期接口协议-评审稿-Draft01-20261212.md)中的主题。斜杠表示同前缀下的多个动作。成交职责按[独立 PTSvr 方案](FICC二期-PTSvr交易后架构-20261214.md)更新。

| 客户端操作 | 目标服务 | 主题 |
|---|---|---|
| 识别候选 | IntentSvr | `ficc.intent.recognize` 仅返回原文依据、标准筛选条件、方向和识别问题 |
| 自动找券 | 客户端经 GW → BondSearchSvr | `ficc.bondsearch.query/catalog`。只读授权，展示字段由已同步的 FiccBaseSvr 资料补充 |
| 保存、编辑、撤销、恢复 | IntentSvr | `ficc.intent.create/update/refer/unrefer` |
| 详情、范围、重算与操作结果 | IntentSvr | `ficc.intent.get`、`ficc.intent.scope.query/retry`、`ficc.intent.operation.get` |
| 意向列表与增量 | IntentSvr | `ficc.intent.stream.open`、`ficc.intent.view.open/query/close`、`ficc.intent.report.<route>` |
| 加入筛选分组 | 客户端 → QuoteSvr | 从正式记录取得最新条件，必要时用 `ficc.intent.get` 刷新。剔除方向，校验信用和利率适用性，复用 `ficc.filterGroup.query/save` |
| 匹配提醒、已读 | NotificationSvr | `ficc.notification.intent.stream.open`、`ficc.notification.intent.view.open/query/close`、`ficc.notification.intent.read` |
| 查推荐、查证据、反馈 | RecommendSvr | `ficc.recommendation.v2.query`、`ficc.recommendation.v2.evidence.query`、`ficc.recommendation.v2.feedback` |
| 券找人后发送报价 | RecommendSvr → QtIntakeSvr | 另选有效报价和可发送联系人，人工核对 QT 号和文本。仅匹配意向不触发外发。见[发送流程](../design/FICC二期接口协议-评审稿-Draft01-20261212.md#81a-人工发送报价) |
| 从精确报价发起成交 | QuoteSvr | `ficc.trade.create`，引用具体报价和版本 |
| 成交确认、编辑及待办 | FiccPTSvr | `ficc.trade.confirm/update/cancel`、`ficc.workflow.*`。成交待办与意向匹配提醒分别管理 |

### 两种编辑和两种状态操作

录入候选只在本地修改、删除。点击确认才调用 `create`，最多 500 行，按行返回结果并保留失败草稿。正式意向的业务状态和找券进度独立。

| 行情中心操作 | 数据变化 |
|---|---|
| 双击原文后点“保存更新” | 重新识别。有过人工调整时，选择采用新识别或保留人工条件。两者都按原 ID 保存新版本 |
| 双击识别结果后点“保存” | 直接提交最终条件和唯一方向，不再识别原文。版本冲突保留草稿 |
| Refer / Unrefer | 原 ID 上撤销或恢复。撤销退出提醒与偏好，恢复须重新核验可用范围。普通编辑不改变撤销状态 |
| 加入筛选分组 | 选一条有效记录，按市场生成草稿或合并已有分组。同字段取并集，不同字段取交集。保存前复核来源有效性与版本，取消无写入 |

## 3. 服务间接口与数据来源

| 数据提供方 → 使用方 | 通道 | 如何使用 |
|---|---|---|
| CRMSvr → IntentSvr | `stc.crm.search/get/resolve` | 后台准备正式客户目录，校验联系人和机构关系。姓名不能替代内部标识 |
| FiccBaseSvr → 客户端、IntentSvr | `ficc.reference.sync` | 客户端展示录入页资料，IntentSvr 提供正式范围明细。DM 基础资料、评级与估值缺失保持空值，匹配时不逐券回源 |
| DM 筛选宽表 → BondSearchSvr | 后台加载 DM 快照，由服务内部的 BondSearch Core 执行债券筛选 | 保留 Core 字段、操作符、缺失值与 NCD 口径。筛选数据版本与 BaseSvr 的估值日期分别标识 |
| IntentSvr → NotificationSvr、推荐服务 | `ficc.intent.internal.snapshot.open/page/close` | 消费端读取权限范围内的意向目录并取得固定版本和续传位置 |
| IntentSvr → 同上 | `ficc.intent.internal.scope.query` | 依据 `intentId + dataVersion + scopeVersion` 拉取完整券代码，校验去重数量、摘要和数据水位。客户端的一页预览不能替代完整券集 |
| IntentSvr → 同上 | `ficc.intent.internal.events`、`ficc.intent.internal.events.query` | 发布意向变更、撤销、恢复及范围变化。按序补拉，版本失效后丢弃旧计算结果 |
| QuoteSvr → NotificationSvr | `ficc.quote.events`、`ficc.quote.event.query` 及内部状态快照 | 以有身份和版本的有效精确报价做匹配。仅有最优行情快照无法还原逐笔事件 |
| QuoteSvr、IB → RecommendSvr | QuoteSvr 提供授权报价。IB 汇集全部渠道成交，具体取数方式和主题待核实 | 销交成交由 FiccPTSvr 送至 IB。推荐服务从 IB 统一取成交，不另外订阅 PT 成交事件 |

### 3.1 四个业务服务直接调用 BondSearchSvr

**2026-12-14 架构决定**　将 BondSearch Core 封装为独立服务 **BondSearchSvr**。四个调用方共用同一套债券筛选接口，业务状态与权限分别留在各自服务。以下是建议的调用时机和缓存边界。

| 调用方 | 何时向 BondSearchSvr 请求券集 | 留在调用方的工作 |
|---|---|---|
| QuoteSvr | 打开或调整行情、报价管理视图，按债券属性查历史报价 | 在本地叠加报价方向、状态、价格、归属和可见性。历史按最新债券条件过滤，展示当时报价快照 |
| NotificationSvr | 提醒筛选分组建立、修改或筛选数据换版时 | 维护本地匹配索引。匹配已有意向时，使用 IntentSvr 发布的范围和版本 |
| RecommendSvr | 按推荐任务中的债券条件筛选候选券 | 依据授权证据排序。若目标是已保存意向，读取该版本完整券集，附加筛选只在原范围内收窄 |
| IntentSvr | 正式记录保存、编辑或筛选快照更新时 | 保存人工确认条件，校验返回版本和完整性，发布意向范围、变更及失效事件 |

**调用约定**　客户端通过 GW 另有只读找券入口。首批结果返回总数、代码、固定数据版本和续页位置。过期重新查询，禁止跨版本混页。提醒和推荐取正式范围时沿用意向版本，不能用录入页数据替代。

**实时路径**　每笔报价到达时只查本地已就绪的券集或索引。筛选调用和刷新由独立异步任务执行，按条件及数据版本复用结果。新条件尚未完成时报告处理中，超时明确报错，不能当成空集合或放行全市场。旧条件已撤销或改版时立即停用旧范围，迟到结果不得复活它。首次加载与刷新失败须分别报告。

## 4. 意向变化时，谁停止旧提醒

1. **编辑或撤销。** A 把“两年内”改为“一年内”，IntentSvr 递增 `dataVersion` 并发布事件。NotificationSvr 收到新版本后先停旧索引。撤销同样停止匹配，恢复沿用原意向编号并递增业务版本。
2. **数据刷新。** 条件未改、BondSearchSvr 筛选快照更新时，IntentSvr 异步重新查询并生成新的 `scopeVersion`。消费者固定版本取齐所有页，校验后整体切换。推荐服务同步使旧查询凭据失效，不把不同版本的候选拼成一页。
3. **防重与恢复。** 只允许有效意向和 `ready` 或 `partial` 中可靠的券代码参与匹配。按意向、业务版本、报价、报价版本和接收方向去重。范围刷新本身不应重复提醒。失效事件到达后旧提醒标记失效，已读状态与有效性分开。
4. **保存时生效。** 10:00 保存、10:01 出现反向报价、10:02 券集就绪。按 V2-031，须补匹配这笔仍有效且可见的报价。重登或切换日期不重弹历史命中。跨服务事件位置与重放窗口仍需联调，窗口不足应报告缺口。

## 5. 当前进度与关联设计

当前已验证的是本机识别模块和原型适配器。服务间协作、GW 正式接入、完整券集、双源恢复、推荐及成交联动均为设计目标。本稿未修改代码，未执行端到端联调。

- [二期全系统架构](FICC二期整体架构-20261214.md)列出独立债券筛选、IB 全量成交来源和按场景划分的业务主题。
- [IntentSvr 内部识别与学习](IntentSvr-架构与技术路线-20261213.md)解释如何把自然语言转成条件并控制模型发布。
- [QuoteSvr 内部架构](QuoteSvr-内部架构与二期撮合-20261213.md)解释精确报价、价格簿和执行指令。[PTSvr 交易后架构](FICC二期-PTSvr交易后架构-20261214.md)解释收到执行回报后的处理。
