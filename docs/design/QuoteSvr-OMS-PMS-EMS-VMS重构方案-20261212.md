# QuoteSvr 模块化重构方案：OMS / PMS / EMS / VMS

状态：设计评审稿，待用户确认；没有产品实现、配置切换或本轮性能测试。

源码基线：主目录本地 main/8bdfc3b1；Notification 已交付 V1.10.44。客户端仅核对 `colleague_20261029/stc-client`，本地 HEAD 68cbffde，源码导入 25d30318 对应同事 67ede75fc。生产部署版本与本地不是同一事实，实施前核对 QA/生产包及配置。

## 1. 目标、非目标和重构约束

将单体内部按业务职责解耦：OMS 拥有报价事实，PMS 维护价格/深度，VMS 维护用户视图，EMS 为二期执行成交提供边界。这里的 PMS 使用用户指定的 Price/Market 含义，不指组合管理系统。

目标不是改类名，而是让无关报价、不同券、不同 View 可以独立推进；让启动同步读取持续维护的版本化 Book，不再现场重建；消除 QuoteService 全局业务锁及其间接串行调用链。

硬约束：

1. 保留现有前端主题、字段、类型、空值/缺字段、错误码、权限、排序、分页、推送和重连契约。相同输入和依赖状态下，业务结果须等价。
2. 重构先建立黑盒特征测试，再抽取接口和迁移状态；复用既有校验、状态转换、去重、筛选、排序与投影，不重新另写一套业务规则。
3. 发现旧行为错误，登记缺陷并单独批准；不能以“新架构更合理”为由修掉旧行为，也不能把已知错误无条件奉为业务预期。
4. 实时业务执行器内无数据库/文件/网络等待，无 Future.get/join，无 CallerRuns I/O。持锁仅短时内存核验和提交，不跨模块调用。
5. 线程数、逻辑分区数、用户数、View 数彼此解耦。不采用一券一线程或一 View 一线程，不把所有事件放进一个计算线程。
6. 前端、BondSearch Core 和二期业务本轮不改。Common 若需扩展内部同步协议，先列出兼容增量并确认；保留原公共 API。
7. 本轮不顺带引入 Aeron/Kafka、外部服务拆分或新的 ID 方案；QT trace 设计仍按原待确认状态。业务指纹不因内部事件封装变化而改变。

## 2. 已有实现与可复用位置

路径均相对 `iteration1/cgws-ficc-saletrading-quotesvr/src/main/java/ficc/quote/`。行号仅定位本次基线，方法名为长期追溯依据。

| 现有位置 | 已有能力 | 实际耦合/重构动作 |
|---|---|---|
| QuoteResource、handler/QuoteHandler | BBox生命周期、GW/session身份、识别/内部调用分流 | 保留协议适配器；目前handle返回同步Map，需验证框架延迟应答能力，不能假设可直接改async签名 |
| QuoteService:56、handle:324、write:615 | 当日quotes/settings、写入状态机、回执、历史、事件 | 抽取OMS及设置服务；handle共享monitor包住多数分发和整批写入 |
| QuoteService.write:878附近 | 提交后rememberWorkingQuote→committed→views.changed→排队计算 | 同一调用栈连接OMS、PMS、VMS，须改为提交变更集；先保留同步适配，再迁移调度 |
| ActiveQuoteIndex | ACTIVE六字段去重；机构/联系人为空不建键 | 原封复用键定义，保持同一原报价只能Unrefer一次 |
| QuoteEdits、QuoteLifecycle、QuoteDayPolicy、QuoteEndOfDay | 字段编辑、正式历史判定、业务日和截止、日终恢复 | 复用算法和配置，不把日终擅自固定为某个新时间 |
| PriceBookService:54、changed:143、buildBook:414附近 | ACTIVE按券索引、版本、行情行缓存、收益率比较和原价展示 | 是PMS起点，但FULL簿仍按调用筛选、转换、排序；不能宣称已有完整持续有序簿 |
| CalSvrQuoteYieldResolver、QuoteService.completeQuotePrices:915 | 异步算价、缓存和完成回调、过期结果判断 | 保留计算口径和失效规则；回调改成OMS/PMS拥有者处理的版本事件 |
| ViewService、ViewBuild、MarketQuoteView、BestPriceView、QuotePageSnapshot | 会话域Stream、增量成员/分页、共享行缓存、锁外初始构建 | 直接演化为VMS；ViewBuild最终追平仍回全局锁，changed遍历Streams并同步重算 |
| ReadQuery、LocalSearchSvrClient、HistoryReadPool | 当前查询捕获引用后锁外筛选；历史独立连接池/SQL | 复用读取和SQL；捕获仍复制全quotes Map，完成/游标又回全局锁 |
| QuoteMatcher、FilterGroupRules、ReferenceData | 权限范围、共享分组、Core/DM字段语义 | 保留筛选规则；把可变settings引用改成有版本快照，刷新触发定向失效 |
| AsyncQuoteStorage、QuotePersistenceState、OrderedQuotePersistence、PgQuoteBatchSink | 当日内存幂等、有界写队列、跨日冷核查、后台有序事务 | 必须保留；QuotePersistenceState共享sequence/Set/Map依赖现外层锁，不能直接并发调用 |
| OrderedQuotePublisher | 有界异步发送、满队列走RESET | offer前已JSON编码，且全服务一个发送线程；拆成按stream/内部流隔离输出，保留RESET规则 |
| IntakeCreateEndpoint、Intake、IntakeMemoryRecords | QT接入、来源去重/回执、CRM预取、兼容路由 | 保留同事Parser交互和已迁到QtIntake的路由；检查真实QT入口及legacy分支，不能只测试手工create |
| HistoricalQuoteLookup | 跨日摘要命中后由两线程查询 | 调用线程仍get(3秒)，属独立冷核查但仍占入口线程；改continuation需核验框架，不混入OMS池 |

当前没有完整成交域实现；RecognizeIntentionService 是精准识别适配器，不是 EMS，也不是已实现的二期模糊订单模块。

## 3. 必须冻结的业务契约

| 契约 | 重构默认保留 |
|---|---|
| 报价生命周期 | PENDING_CONFIRM、ACTIVE、REFERRED、DELETED及allows校验；confirmOnCreate、clone、unrefer行为和权限 |
| 幂等 | owner/topic/requestId的结果重放，异内容冲突；clientQuoteId唯一；跨日旧请求仍能核查并返回原结果 |
| 有效报价去重 | ownerUserId+side+securityId+settlType+institutionId+contactId；新有效报价使旧有效报价Refer，非丢弃新报价；空机构/联系人原规则不变 |
| Unrefer | 生成新quoteId，原记录不复活；每个原报价最多还原一次，新报价再次参与去重 |
| 批量 | 当前最多100项，逐项结果和已成功项不回滚；后续异常/重试恢复前缀。跨请求可否插队见取舍D1 |
| 历史/时间 | 未确认过期不进入正式历史；主列表每报价最终记录、明细独立；quoteTime不被撤销动作改写；日切和时区沿用配置 |
| 行情 | ACTIVE参与；展示原quoteType/price，排序按现有换算收益率。当前buildBook为Bid收益率升序/Ofr降序，同收益率按真实updateTime降序再quoteId；并列共档 |
| 个性化价格档 | 先权限/筛选后排名；过滤掉前档后重新编号，BEST保留所有并列第一，DEPTH按档数不是条数。不得擅自新增按settlType/quoteType分组规则 |
| 计算失败 | 保留原有可展示范围、calculationIssues及异步补算语义；旧计算结果不能覆盖新报价；不拿估值代替报价 |
| 筛选 | 信用行情含NCD与细分券种不同语义；DM/Core映射、同字段组合/跨字段组合、搜索三框和历史口径保持现状 |
| 会话/推送 | Stream属于session+domain，View属于该Stream；序号为十进制字符串，HEARTBEAT占号；viewId复用规则、页summary、RESET/重连保持 |
| 持久化 | 当前正式运行先预留有界保存队列再发布内存，DB异步；不能把Notification用户批准的任意故障取舍自动套用到报价或成交 |
| 外部输入 | QT账号/归属/来源ID与CRM匹配规则、未知字段容错和Parser接口沿既有基线；不连带完成暂停的QT Refer协议设计 |

业务语义还包括成功应答后读取、跨页成员变化、权限收紧后的数据泄露、关闭View后是否仍推送；不能只比较JSON字段名。

## 4. 模块状态所有权

```mermaid
flowchart LR
    GW[现有GW与协议适配器] --> PREP[身份及外部依赖准备]
    PREP --> OMS[OMS 分区报价事实 / QuoteBook]
    OMS --> PMS[PMS 按券价格簿 / PriceBook]
    OMS --> VMS[VMS 每View镜像]
    PMS --> VMS
    VMS --> STREAM[每Stream顺序与协议适配]
    STREAM --> OUT[独立有界网络输出]
    OMS --> SAVE[独立有界持久化]
    PMS --> SYNC[版本快照与增量同步]
    OMS --> SYNC
    SYNC --> N[NotificationSvr]
    EMS[EMS 二期执行域 待实现] -.原子业务命令边界.-> OMS
```

箭头表示有版本的命令/变化传递，不表示同步RPC或持锁调用。历史读取、目录刷新和恢复各自独立。

### 4.1 OMS：唯一报价事实写入者

拥有：QuoteBook的版本化QuoteRecord、当日生命周期、quoteId索引、有效六字段索引、clientQuoteId/Unrefer占用、命令幂等进度。设置与来源记录作为独立子服务拥有自己的状态，通过明确接口参加需要的提交；不让PMS/VMS修改报价。

保留QuoteRecord协议模型，但发布后禁止修改，包括嵌套source；以新对象替换。初始阶段以封装和测试约束不可变，后续可引入内部只读包装，不改wire DTO。

建议使用明确的命令上下文替代ThreadLocal跨线程传递：身份、requestId、已准备CRM/资料版本、旧报价版本、业务动作、结果前缀。网络/冷历史读取完成后把上下文排回目标业务队列，再核验版本和权限。

事务范围是一项业务变更及其替换旧报价，不是整个服务；可生成 `QuoteChangeSet`（设计内部名）：操作标识、before/after引用、去重引起的多报价变化、历史/事件/回执写入描述。不能把价格计算、所有View更新塞进OMS事务。

### 4.2 PMS：全局行情派生状态

拥有：按券ACTIVE成员索引、计算结果版本、每侧可比收益率有序索引、报价至价格条目映射、券簿版本。复用PriceBookService的比较器、entry/fillCalculatedPrices和计算失败行为，先抽取纯函数而非重新实现。

全局无用户筛选的Book保持完整成员。用户筛选后仍要形成个性化密集档号：全局第1档被过滤时，下一可见档成为用户第1档。内部可以维护价格组有序树，避免每次插入最优价就修改所有内部条目的整数level；输出时按该View可见价格组投影现有MDPriceLevel。

不能为每个用户深复制完整PriceBook。共享不可变价格行和排序键，View仅维护其命中集合和必要有序索引。真正发生的全档位变化、页边界变化仍须按原协议输出，不能为性能静默省略。

算价结果带quoteId/quoteRevision/参考资料版本/计算参数版本，PMS不直接回写OMS；通过完成命令让OMS核验并生成报价更新。PMS接收这个更新，避免两处同时写同一个报价结果。

### 4.3 VMS：每个View拥有自己的镜像

ViewKey=(sessionId,domain,viewId)。拥有筛选定义版本、权限版本、所消费Book位置、命中ID、排序索引、分页、summary、rowVersion及构建代次。独立串行mailbox运行在可配置共享工作池，同一View不重入；不同View不共用service monitor。

Stream另有轻量所有者，负责session生命周期、现有连续序号、按序输出和恢复；不做筛选/排序。多个View仍共享其原Stream，不能各自从1编号。客户端GatewayReportStream严格检查+1，不能把内部分区号传给它。

初次构建：注册构建代次及增量接收位置→捕获不可变Book根→异步构建→在本View队列追平固定边界→安装→返回原协议快照。持续变化不能要求“等全市场静止”；关闭/换条件/断线使旧代完成结果作废。期间内存超界按现有RESET/NOT_READY契约处理，不增加无限追赶列表。

依赖路由建立候选View索引：指定券集合、用户权限域、分组ID、字段依赖；宽泛条件另有明确fallback候选集。索引只允许多选候选，不允许漏掉从“不匹配”变“匹配”的View。对before和after都取候选，权限/资料/分组刷新也是事件。

不能承诺一笔报价只更新一个View：若所有用户都订阅同一热门券，真实扇出不可消除；通过共享投影、并行View计算、公平调度和有界输出控制成本。

### 4.4 EMS：本轮仅预留职责与一致性接口

未来拥有执行指令、成交/撤销/确认状态机、外部回执和执行幂等。成交关联报价数量变化使用同一业务变更集协调，不能EMS改一次DB、OMS再改一次而暴露中间不一致。

本轮不实现成交、不新增虚构endpoint/空表/模拟成功；不把现有报价确认误称成交确认。二期设计的成交落库、IBOR发送、失败补偿和成功语义另行审批；不能沿用行情允许丢中间态的策略。

### 4.5 基础服务：不藏在四个模块内形成第二把大锁

- ReferenceCatalog：DM/Core/CRM/用户目录只读版本；后台刷新原子替换。保留既有CRM按请求匹配方案，不擅自改全量预载。
- SettingsCatalog：owner+settingId写入边界，发布版本化分组；定向通知相关View/提醒。
- HistoryQueryService：复用HistoryReadPool/SQL，独立资源池，不占实时业务池。
- CommandReceiptStore、PersistenceDispatcher、StreamDispatcher：有独立所有权和预算，不靠QuoteService monitor隐式保护。
- 生命周期协调器：启动、日切、主从角色/停止代次；异步准备恢复代，完成后受控切换，不让请求线程发现断库后全量加载。

## 5. 锁与执行模型：目标及迁移顺序

| 当前位置 | 新保护范围/执行者 | 禁止保留的成本 |
|---|---|---|
| QuoteService.handle/write共享锁 | OMS相关键的短内存提交；命令准备在独立阶段 | 整批100项、所有View、查询、CRM/DB等待 |
| ActiveQuoteIndex及QuotePersistenceState共享Map | 归属分区/业务键协调；显式事务对象及幂等请求门闩 | 以ConcurrentHashMap替换后就宣称事务安全 |
| ViewService.changed/updateView | 每View有序mailbox | 一个报价线程遍历并计算全部Streams |
| ViewBuild最终reconcile/ReadQuery捕获 | Book版本根+View自己的安装边界；游标注册表短操作 | 全quotes Map拷贝、末轮重算占服务锁 |
| Cal完成/refs刷新/身份失效/日终 | 定向版本事件、各所有者队列 | 回调统一synchronized(service) |
| handleInternalRead/statePage/feed | 快照会话+只读Book，后台分页编码 | 全量价格重建、JSON编码占报价锁 |
| OrderedQuotePublisher单发送线程 | 每Stream逻辑发送序列，可配置物理发送池；内部同步流独立预算 | 一个慢连接堵全部用户；offer前大JSON编码 |
| PgStore ensureStorageReady恢复 | 独立恢复流程、代次与就绪状态 | 原线程锁内全表加载；需区分已启async时ensureConnected只是内存检查 |

OMS建议首先使用有明确所有者的逻辑分区，例如(ownerUserId,securityId)；同分区按序执行，不同分区并行。固定逻辑分区数独立于工作线程数，冲突/迁移有显式规则。热门同owner同券的细分六字段并行是后续可选细化，不把它作为本轮默认新增复杂度；该分区内真正独立的键若成为瓶颈，再按证据细分。

跨券修改不可直接搬对象：预先确定旧/新分区及幂等/原报价占用，按稳定顺序短时取得相关提交权，重新核验revision/去重成员，再原子发布变更集。竞争失败释放提交权，由有界队列重排，不能持一边等待另一边。跨分区快照只能看已提交变更集，不能看到旧券已删、新券未加的半状态。

具体键与提交步骤：

1. 请求门闩键为(owner,topic,requestId)，同请求重试合流；批内结果按输入顺序累积，不能两个工作线程各写半份前缀。
2. clientQuoteId占用键为(owner,clientQuoteId)，Unrefer占用键为原quoteId；它们可能跨security分区，不能只靠券锁保护。
3. 旧quoteId及其旧/新六字段键都进入提交集合。读取旧值后取得提交权再复核revision；变化则重新准备，不能用旧键锁保护新记录。
4. SQL描述、事件载荷和引用对象在临界区外预构造；提交前核对引用版本，并预留完整持久化/事件容量。容量预留必须可取消，不能在失败重试后泄漏。
5. 提交集合内完成占用、索引替换及已提交版本标记；每个消费者仅消费已提交描述。跨分区读以提交标记/固定版本截面为准，不能遍历当前多个ConcurrentMap声称得到原子快照。
6. 锁释放后分发不可变变更集及完成通知；下游独立推进。原始事件顺序、可见性和全局位置仍受第6节及D1—D5约束。

这些是设计约束，具体多分区提交实现必须在P4先用故障/竞态测试验证。不可用“分区线程”四个字省略跨分区原子性的实现和证明。

不把异步I/O等待放在分区线程中。队列满时不能阻塞等待或同步回退；按现有1009/RESET边界处理。共享预算使用短原子预留，配合分区保底/上限以防热门分区吃光容量；预算改变可见拒绝行为，默认阈值须在基线核对后确定。

PMS按securityId有序，单券内维持明确版本；多券可并行。热点单券构造/大View按工作量分段让出物理线程，但同一状态不得被两个任务同时修改。阶段性中间结果只在完整版本形成后发布，不能以让出线程为由暴露半本簿。

不默认每次启动随线程数重新hash业务分区；运行中迁移采用暂停该分区新分配、排空至已知位置、转移状态、切换路由代次。首版可只支持重启时调线程，不承诺无停机重分片或多机多写。

## 6. 模块间变化传递与一致性

设计示例（仅内部消息，不加到前端报文）：

```
QuoteChangeSet {
  operationKey, sourceEpoch, partition, partitionSequence,
  changes: [ { quoteId, beforeRevision, afterRevision, beforeRef, afterRef } ],
  affectedSecurities, referenceVersion, settingsVersion
}
PriceBookChange {
  securityId, bookRevision, sourceQuoteVersions,
  addedEntries, removedEntries, changedEntries, calculationState
}
ViewDelta {
  viewKey, buildGeneration, consumedPosition,
  membershipChanges, rowChanges, pageAndSummary
}
```

字段是设计名称；先复用既有QuoteRecord/事件模型，通过内部包装传递。内部operationKey可复用现有业务事件标识，不新增影响幂等的hash字段。before/after和变更集发布后不可变，消费者不得修改共享JSON。

处理链：

1. 入口验证协议/身份，CRM/跨日核查等在独立准备流程完成；捕获依赖版本。
2. OMS定位业务分区，验证revision、状态、幂等；预留持久化和必要事件投递容量，生成完整变更集。无容量则不发布成功状态。
3. 相关状态原子提交；保存队列接受与内存可见之间沿用现有成功边界。不可把一次去重拆成互不关联的旧Refer和新ACTIVE。
4. OMS提交事件异步推进PMS、报价View、审计/历史和内部订阅。回执一经完成重试返回同一结果，不重复执行下游。
5. PMS发布券级版本；行情View按自身权限/过滤维护镜像；Stream适配器按现有协议编号和发送。推送持久性/重置规则沿用当前约定。
6. 算价晚到、分组/权限刷新、日切使用各自代次；旧结果作废，重试不改变业务原请求指纹。

例：A为ACTIVE/revision=5，B为PENDING_CONFIRM/revision=1，用户确认B且六字段与A相同。OMS复用原替换规则，产生同一变更集内的A→REFERRED/revision=6和B→ACTIVE/revision=2；原事件先后及时间规则保持。PMS对该券应用一次完整集合，VMS据此移除/加入/更新成员，持久化保存原有报价/历史/回执关系。不能让两个独立异步任务随意分别执行，造成A/B同时有效或只完成一半；若B算价尚未READY，行情沿原Pending/issue语义展示，不借用A的价格补齐。

引用计数/版本根回收必须覆盖View、同步游标、持久化和输出队列：慢消费者有保留上限及恢复机制，不能无限钉住旧Book。页编码、网络缓冲和基础数据也计入内存，不仅统计业务Map。

Book根不能在每次更新复制整个六万条Map；优先沿用不可变记录与按分区/桶结构共享，只复制受影响路径。快照捕获固定分区根和提交边界，后台逐页遍历；多根捕获须验证一致截面，不能靠弱一致迭代。跨模块共享版本引用与PMS就绪版本必须有明确保留/回收条件，恢复快照数量及总字节有预算。

### 6.1 两类序号不能混淆

- 客户端：现有每session+domain Stream连续编号，由本Stream单写者分配；View并行完成后进入这个适配器。只序列化小型输出描述，筛选/排序/编码不在编号锁内。
- QuoteSvr内部：现有quote events为单一epoch/sequence，price snapshots为单一stream/sequence，Notification依赖连续位置；不是前轮Notification已改成的每用户输出流水。

保留旧内部协议时仍需一个短时总序适配点：分配并登记已提交的完整事件描述，维持可连续读取的提交前沿；不能只AtomicLong++后任由N+1先发布、N失败造成永久洞。异步落库不能把最大完成序号误当连续落库水位。

该适配点不能运行业务计算、复制全状态或等DB；须单独测竞争和容量。它仍是吞吐上限，不能宣称完全无限伸缩。若成为瓶颈，可把内部同步/回放升级为分区水位，旧接口留兼容适配器；是否迁移消费者属于D4，未经批准不实施。

### 6.2 读写可见性

默认不接受“写成功后马上查询却回到旧状态”。读请求捕获其应覆盖的提交位置；直接Quote读取已提交Book，View查询在自己的队列追平对应位置后返回。不能用普通缓存TTL掩盖落后。

跨OMS/PMS、跨券移动需要版本关联；PMS计算本来就允许Pending，但不能额外增加无说明的旧值可见窗口。请求应答相对View生效的边界见D2，须先通过旧版本黑盒确定再选择实现，不默认扩大最终一致范围。

### 6.3 入口框架限制

现有QuoteHandler.handle同步返回Map。P0必须核对STC/BBox是否支持延迟应答及取消；有则保留wire协议、改内部完成回调，无则独立限定请求等待适配层，业务池不得等待。后一种仍占接入资源，不能声称端到端完全非阻塞；若容量不满足必须提交框架适配方案，而不是把Future.get偷偷移到另一层。

## 7. 持久化、恢复及失败隔离

先复用现有有界AsyncQuoteStorage/OrderedQuotePersistence，拆开事务状态所有权后再并行，不能同一PgStore连接被多线程使用。首阶段允许后台单写，但明确为阶段性共享吞吐上限，不算最终伸缩性完成。

目标可按独立事务所属业务键路由多个写入worker：每worker独立连接，同键有序；跨分区去重/移动仍是同一数据库事务；回执与其报价/历史/事件不分离提交。全局事件号、进程归属保护、quote_unrefer_records唯一约束和失败重试必须先改造才能启用并行。

恢复水位按各分区连续已落库位置维护，不再用单个persistedCount淘汰所有pendingQuote。旧schema/读接口保留，新增内部元数据使用可回滚迁移；并行提交可能改变历史落库先后，见D5。

| 故障 | 必须隔离/保留的行为 |
|---|---|
| CRM/Parser/Cal慢或失败 | 只影响依赖该结果的命令/价格；其他报价和View继续，队列有界 |
| 一个View计算重/输出慢 | 不占OMS/PMS；其他View可计算；同Stream仍有协议顺序约束，见D3 |
| 一个持久化分区失败 | 不乱序越过该键失败事务；其他独立分区可按批准语义推进，共享预算满时按既有策略拒绝 |
| 同步快照中断 | 固定快照页可重读；换代或超保留窗口明确重新同步，无静默漏更新 |
| 进程异常退出 | 不宣称新增exactly-once/零丢失；保留现有已落库回执和恢复边界，内存已成功未落库窗口不擅自扩大 |
| 主从失主 | 原写入归属失效后停止业务提交/持久化，待恢复新代；不能把并行worker变成绕过fencing的第二写者 |
| 日切/资料换代 | 后台按键分批处理，保持业务日过滤和原规则；状态切换不让旧代恢复任务覆盖新数据 |

日志沿用既有主日志、原值及异步满队列策略；增加模块、partition、view/stream、queue等待和计算耗时等可检索指标，不再制造第二套重复DPS日志。

## 8. 伸缩性设计与证据要求

业务分布：信用券广而稀疏，少数利率券密集；有效基础券约10万不等于10万活跃价格簿。全局Book只维护相应工作集，不为全部无报价券创建空行情簿。

| 扩展维度 | 应随之扩展 | 不能出现 |
|---|---|---|
| 不同用户/业务键增多 | OMS独立分区并行、资源按需分配 | 一个用户批量确认锁住所有用户 |
| 不同券增多 | PMS按券增量维护，稀疏券合批 | 每次更新扫描全市场券 |
| View增多 | 分区调度、候选View路由、共享不可变投影 | 每次变动计算全部View、复制全Book |
| 热门单券增多 | 有序组索引、分段计算、热点任务配额 | 整券巨型任务长占一个公共线程、全局锁 |
| 持久化/输出吞吐提高 | 独立分区worker及预算、后台批量 | DB/慢连接反向占业务线程 |

局部顺序是有意边界：同一报价冲突更新、同一去重键、同券排序、同View和同Stream需要可解释顺序；不是所有事情都应lock-free。每次锁/单写者都要登记“保护状态、最大工作量、竞争范围、排队指标、如何扩容”。

物理池建议分开：接入准备I/O、OMS内存命令、PMS计算、VMS计算、持久化、网络输出、历史读取。不是每池无限加线程；按总CPU/连接/内存预算配置。每逻辑队列有条数/字节/最大任务片预算，公平调度，禁止共享无界线程池或按用户永久增长线程。宽泛View缓存成本按实际命中ID数核算，不能声称共享行对象就没有每View内存。

跨进程水平扩展是后续能力：保留分区路由/版本与显式消息边界可减少将来迁移成本，但本轮仍是单体单主。多节点分片、跨节点原子操作和HA复制未经设计验证，不能以单机多线程测试宣称已经支持。

测试在相同数据、CPU/堆及依赖下对比1/2/4/8工作线程；记录吞吐和P50/P95/P99、锁等待/持有、执行器利用率/队列年龄、DB速率、分配量/GC、每View内存、事件积压、输出恢复。若增加独立分区和CPU仍不增长，必须解释瓶颈，不以“平均延迟合格”掩盖全局串行。

每项基准区分热缓存与冷启动、首包与最终所有目标到齐、请求耗时与持锁耗时。QA Notification 400TPS组件P95不能直接拿来作为QuoteSvr端到端指标。

## 9. 分步迁移：每阶段可审查、可回滚

| 阶段 | 做什么/复用什么 | 放行条件 |
|---|---|---|
| P0 冻结基线 | 核对QA/生产源码及配置；登记主题/消息/业务语义；补协议黑盒、旧版黄金证据；检查BBox异步能力 | 阻塞项明确；旧版关键用例全部可重复，无业务规则猜测 |
| P1 机械抽取 | QuoteService保留Facade；原方法移入OMS/PMS/VMS接口，PgStore适配现实现；暂不同时拆并发/改算法 | 旧新串行黑盒等价，源码diff可追踪原方法 |
| P2 Book只读版本 | 封装替换写入，复用价格比较/投影；建立版本根和只读同步适配，后台页编码 | 查询/行情/内部快照与旧版一致；启动六万场景和变更期间同步无漏重 |
| P3 VMS隔离 | 每View队列/索引/构建代次，Stream独立输出；复用MarketQuoteView/BestPriceView | 多View、慢View、分页/summary、stream连续性及D2/D3获确认 |
| P4 OMS分区提交 | 提取幂等/事务上下文、同键顺序、跨键原子变更集；QT/日终/回调全部迁入 | 同键竞争、Unrefer、跨日回执、旧新券移动通过；D1获确认；无全局业务monitor |
| P5 PMS热点增量 | 维持按券有序价格组，计算完成定向更新，避免FULL簿反复重建 | 比较口径/并列/过滤后档位等价；热门券不拖慢冷券，实际扇出可解释 |
| P6 存储/输出扩展 | 根据测得瓶颈并行独立持久化分区；必要时内部同步分区水位 | D4/D5确认；恢复/进程失主/故障隔离及持续负载验证完成 |
| P7 收口发布 | 删除已替代旧实现/临时兼容开关；更新源码Run/Debug、Jenkins配置、交付文档 | 主目录main集成、完整回归、QA合并部署证据、回滚演练 |

P2包含已讨论的有效报价同步、价格分页和固定版本续页，但它是内部接口兼容扩展，不能直接改变旧通用state查询含义。具体先后可依据风险调整；P1保持旧锁只为建立机械等价，不可称“拆锁完成”。

迁移采用分支抽象/小提交：先Extract Method/Class和接口，再Move State，最后切调度与删旧路径。每个提交不要混入命名全库替换、排序规则改写、版本升级和并发调整。

灰度/影子：只对已提交不可变输入做PMS/VMS影子计算，对比结果；影子不写DB、不调用外部执行、不生成第二条报价/提醒。OMS写入不能在同生产schema双跑旧新。测试使用独立schema和运行实例，对同一逻辑脚本分别回放。

回滚：功能开关按启动选择，不允许运行时同一状态两套写者。排空或明确记录异步尾部→停服→核对兼容schema/事件→旧包恢复→黑盒冒烟。只关闭开关不等于安全回滚；新增不可读落库格式必须先提供兼容路径。保留已发包和哈希，不覆盖原件。

## 10. 需要用户取舍的语义点

以下都不是已批准变更。能够保持等价的机械抽取不需要新业务决策；有关项在对应阶段开始前单独讨论，不把一次方案批准解释为全部取舍默认同意。

| 编号 | 现状/限制 | 建议及代价 | 未确认时 |
|---|---|---|---|
| D1 批量跨请求交错 | 每项独立保存，但整批write仍在全局锁；其他写请求不能插在两项之间 | 建议保留每项原子、同批输入顺序/回执前缀，允许无关请求穿插；同批多项同键仍有序。改变并发调度可观察结果 | 不宣称OMS分区写入已等价完成；P0捕获并发语义后询问 |
| D2 成功应答与View生效 | 当前正常write返回前同步views.changed；网络推送本来异步 | 建议OMS完成后允许应答，随后查询强制读到对应提交位置，推送异步；这改变“返回时所有View已算完”的边界 | 保留旧完成边界或留旧路径，不能偷换成随便读旧值 |
| D3 同Stream多View帧 | 当前一次publishChanges合并多个View到同一UPDATE | 默认保留按原操作聚合，计算并行但同Stream聚合可能等慢View；若改每View独立帧可进一步隔离，却改变跨View同帧可见性 | 保持原帧语义；不把字段不变等同语义完全不变 |
| D4 内部全局事件位置 | Quote内部单一sequence，消费者要求无缺口 | 先保留轻量兼容总序，测其极限；若升级分区位置，仅影响内部消费者/回放，共享库范围需确认 | 不改既有序号和消费者 |
| D5 跨键落库先后 | 现后台单writer全局FIFO，跨键历史入库有先后 | 多writer保留同键顺序与每项事务，跨无关键可先后不同；连续水位需重做 | 暂保留单writer并标明容量上限，不把后台串行隐藏成已全面扩展 |
| D6 中间态合并 | Notification可合并不等于Quote Stream也获准合并；报价操作reports有审计用途 | PMS/VMS计算可共享但默认不丢已约定的操作reports；要合并报价推送中间态另批 | 按旧输出行为保留 |
| D7 其他旧行为/限制 | 100项批量、20 View、查询10000等限额及已知缺陷 | 不是本次性能重构的自动修改范围；新增预算/超时若更严格同样列差异 | 原限制/错误码沿用，缺陷单独处理 |

异步丢失窗口、成交持久语义、权限刷新时效、前后端原价/档位、交易日/清算速度均不得借本次重构改变。

## 11. 黑盒测试、性能与交付

详细矩阵见 [协议黑盒回归计划](QuoteSvr重构-协议黑盒回归计划-20261212.md)。本轮仅列测试计划；实际仅执行旧工具list-cases确认默认219例，没有登录、创建报价或压测。

配置注册44个主题及18份相关源码/配置哈希见[设计核查清单](../test-results/quotesvr-refactor-design-inventory-20261212.json)；这是静态登记，不证明44个主题已在实际QA逐个验证。

以真实GW登录→请求→订阅→客户端模型应用推送→查询/历史对照为主要验收。保留同事客户端源码不改；Python实现协议消费者不等于真实WPF缓存已验收，QA另做小量真实客户端冒烟。

每阶段要求：旧版和候选在隔离环境运行同一用例；跨副作用的ID/时间建立因果映射而非任意删除字段；独立业务断言与旧版差分同时存在。所有关键功能PASS、所有差异已解释/获批、无核心BLOCKED，才能称功能回归完成。

压力场景计划：6万待确认+1万有效；6万有效的信用稀疏/利率热点/混合；30用户混合更新及订阅；100用户扩展曲线；120天×2000历史、5TPS。沿用已给主要接口P95<1秒、历史<2秒目标，启动同步时间目标另确认。笔记本4GiB服务堆、约2GiB基础资料预留，不能多实例同时压测；100用户长测可交QA更大机器。

发布每阶段只做经确认的范围；本地main、QA源码邮件和生产部署分别登记。代码邮件附增量纯Python脚本、运行方法、依赖基线、配置/DDL兼容与回滚、实际测试证据；未验部分明确候选。原客户端、Core、其他同事服务及用户未提交修改不混入包。
