# QuoteSvr 持锁 I/O 审查（2026-12-05）

## 结论与范围

问题不止 QT 接入查询 CRM。当前实现仍把外部查询、数据库事务、连接健康检查/恢复、事件输出和同步日志放在共享报价锁内。此前把普通请求的部分 CRM 预读取与历史 SQL 移出锁，没有覆盖完整调用链，不能称为已全面解决。

本轮仅修改开发规则和审查文档，未修改产品代码、未执行压测、未部署。规则已列为根目录 AGENTS.md 和《开发手册》的第一条。源码核查不等同于真实接口整改验收。

源码基线：`.tmp/qa-source-mail-20261117/backend`，分支 `codex/qa-return-20261125`，HEAD `a711af678632571c2d6eb569199e12322a331ac5`。以下类默认位于 `iteration1/cgws-ficc-saletrading-quotesvr/src/main/java/ficc/quote/`；Common 类位于同一 backend 的 common 工程。行号按本次工作树定位。

工作树已有未提交的 QuoteService、QuoteMatcher、QuoteTextSearch、PriceBookService、ViewBuild、NotificationService 改动及未跟踪 ReferenceRead，本轮均未修改或提交。尤其 ReferenceRead 已尝试把基础资料读取移出锁，但尚未提交/验证，不能代表生产已修复。

## 已确认的调用链与整改目标

| 项目 | 持锁入口与 I/O 位置 | 实际影响 | 整改目标 |
|---|---|---|---|
| QT 名称识别 | `QuoteResource:372 synchronized(service)` → `IntakeCreateEndpoint.createDirect` → `QtCounterpartyResolver.findUnique` → `ReferenceData.queryCrm` → `StcCrmClient.request` | 整个 CRM 分页查询在报价锁内；查询完还进入写入和推送 | 名称解析在锁外完成，同一接入请求复用结果；在提交时重新校验路由/报价状态，保留幂等 |
| 普通写入 CRM 漏项 | `QuoteService.handle:338` → `write` → `validateCounterparty:1116/1135`；`prepareCounterparties:404` 未包含 clone、unrefer；`CounterpartyLookup.resolve` 缓存漏项直接远程回退 | 带 CRM 信息的复制/还原，以及预读取未覆盖的历史报价或批次后续项，仍可能在锁内请求 CRM | 所有写入入口统一准备依赖；漏项不能在持锁时隐式远程补查，应退出准备阶段后重新校验 |
| 基础资料/CRM 下拉接口 | 已提交代码 `handle` 在锁内执行 `reference`；`reference:1757/1810` 查询 CRM，`securityPage` 读取资料 | 下拉搜索、按 ID 读取也可阻塞报价。工作树 ReferenceRead 只解决部分读取范围，未验收 | 读取和分页投影在锁外，仅短锁登记游标；存储检查也需同步整改 |
| 群路由及归属用户 | `QtGroupRouter.apply:90`/`reload:72` → route/delivery SQL；`selectAccount` → `StcQtOwnerDirectory.resolve:51` 查询 STC 用户表 | 每个路由校验可能多次访问 STC；定时重载也占报价锁，不能只移出 CRM 后就宣布修复 | 独立连接锁外读取目录/路由；发布不可变路由快照；首次路由和去重记录用事务/唯一约束决定，提交后校验版本 |
| 交易员姓名筛选 | 持锁的视图刷新/价格查询 → matcher → `QuoteTextSearch.prepare` → `owners.get()` → `StcOwnerSearchDirectory.get:37` | 目录 60 秒过期后同步查询 `stc_tbook_users`；既持目录锁，也可能持报价锁 | 后台刷新目录，在锁外构建新快照，再短时替换；明确刷新失败与旧快照规则，不默默改变停用/可见性语义 |
| 连接健康检查及故障恢复 | `QuoteService.ensureStorageReady:194` → `JdbcStore.ensureConnected:149` → `db.isValid(1)`、连接建立、advisory lock、恢复查询；随后 workingQuotes/settings/tail | 不仅断连时：正常运行每隔至少一秒触发的校验也可能访问数据库。恢复期间加载工作集，会阻塞其他使用报价锁的请求 | 连接健康检查和完整恢复在独立恢复流程执行；锁内只检查准备状态/代次、替换已构建快照，协调写入的恢复屏障 |
| 历史查询残留入口 | `ReadQuery.complete:60`、`ReadPage.complete:96` 重新进入锁并调用 ensureStorageReady；ReferenceRead 同样如此 | 主要历史 SQL 已在锁外，但查询完成后仍可能被数据库健康检查/恢复拖住 | 返回前只检查内存代次和游标状态，不同步执行数据库恢复 |
| 报价与分组事务 | `handle` → `write:576–783`、`settings:1482–1590`；`get:447` 缓存未命中读库；`source:1435`、事件追补 `store.rows:1722` | 回执、去重、报价/历史/事件保存、commit/rollback 与普通查询共享同一监视器；磁盘或数据库慢会扩大到全局排队 | 将事务交给明确的有序写入流程；不占共享内存锁执行数据库 I/O，提交后短锁发布内存状态与事件序号；重新设计失败及恢复一致性 |
| 计算结果回写 | `QuoteResource:175 synchronized(service)` → `completeQuotePrices:821` → quote/history/daily/event SQL 与 commit | CalSvr 请求已经异步，但计算成功后的数据库回写仍持报价锁 | 纳入有序写入流程，提交前后验证报价版本，不能用旧计算结果覆盖新报价 |
| 日终 | `QuoteEndOfDay.recover:36` → `dayEndBatch`；`cancelExpiredQuote:903` 为 synchronized 方法并执行事务 | 已做到每笔而非整批持报价锁，但批量读与每笔事务仍是锁内 I/O；recover 自身锁也覆盖整个任务 | 锁外分页读取、逐笔有序提交，短锁只执行状态确认/发布；保留过期待确认不入正式历史的规则 |
| 推送与日志 | `committed:1168`、`ViewService.changed/referencesChanged/heartbeat/storageRecovered` → `publish.accept` → `QuoteResource.publishThrough:267` → DPS 日志及 `QuoteStream.send` | 调用在持锁线程上发生；本机 Log4j 使用同步 RollingFileAppender/ConsoleAppender，日志写盘已确认。推送进入 STC 输出组件，不能当成已经锁外 | 锁内只生成必要的事件描述/序号；锁外按序编码、记录日志、发送。明确队列上限、失败恢复与重同步，不允许无界队列或静默丢业务事件 |

### 推送边界的证据限制

`control/QuoteSvr/streams.xml` 将 QuoteStream 连接到 RtOutputStream，`streamCfg.ini` 为 `publishSleepTime=-1`；本地 `iteration1/sc-app-stc/.../NetRtOutputStream.java` 的 onData 默认直接调用 publishMessage，随后调用 netServerResource.publishMessage。QuoteSvr 侧未显式切换到自己的锁外输出线程。

但本轮没有对部署的框架 JAR 的 StreamAdapter.send 调度行为及底层 socket 写入做运行时阻塞验证，因此不能直接断言每次 socket 写操作都在报价锁内。已确定的是锁内 DPS 同步日志、编码及输出入口调用；整改不能依赖“框架也许异步”的假设。

## 其他锁和已经区分的调用

- **CalSvr 远程计算**：`CalSvrQuoteYieldResolver.resolve` 调用有界 ThreadPoolExecutor.execute；真正 transport.request 在 calculate 工作线程。默认拒绝策略没有 CallerRuns 回落。本轮未发现它直接在报价锁内等待远程计算；异常/离线日志及结果回写另按上表处理。
- **ParserSvr 识别、登录身份解析**：QuoteResource 中 parserTransport.request、identity.resolveUser 位于报价锁外。精准识别仅扫描待撤报价候选时短锁；不能将“调用了 Parser”直接列为持报价锁的问题。
- **FiccBaseSvr 正常读券资料**：FiccBaseDataClient.security/querySecurities 读已下载的内存快照，不是每次向 BaseSvr 发请求；下载刷新在另外的流程。旧 StcBaseDataClient/Bridge 则包含按需请求，属于仍需约束的适配器边界，不能把前者和后者混为一谈。
- **结算日期锁**：RecognizeIntentionService 的 SETTLEMENT 锁保护非线程安全解析器，独立于报价锁；所查 WeekDateSettlement → BaseSvrClient/BaseSvr2Client.IsHoliday 读节假日缓存。深层异常日志仍需检查，不能扩大到“所有共享库都已经证明无 I/O”。
- **Common 的小锁仍有日志问题**：ReferenceData.logMissingBridge 在 synchronized(this) 内写 WARN；querySecurity 在 missingQueryReferences 锁内写 WARN。即使不持报价锁，也应改成锁内决定是否记日志、锁外输出。
- **目录与字典锁**：StcOwnerSearchDirectory.get 持自身锁读库已列入问题；DictionaryReplyCache 在自身锁中执行 build Supplier 及序列化，当前不能把它当作无限制的外部回调入口。QuoteTextSearch.bonds 也在自身锁内调用可替换的搜索函数，FICC 快照实现与旧 STC 远程实现要分别验证。
- **DPS 配置文件读取**：reload 持日志配置对象锁读取文件，正常热加载在专属调度线程；logJson 只读 volatile 策略，没有每次写日志都读配置。它不属于已经确认的报价锁内读配置，但配置锁本身可改成锁外读取、原子替换。
- **纯内存工作也有上限要求**：ViewBuild 最终 reconcile、snapshot/image、视图推送构建可能在报价锁内进行筛选、排序和序列化。即便没有 I/O，也不是自动合格，需单独限制规模和验证持锁耗时。

## 为什么前次修复没有覆盖

前次修复针对普通 handle 的 CRM ID 预读取，以及历史查询的 ReadQuery。QT 从 QuoteResource 的专用分支进入，并调用 write，绕过普通预读取；预读取名单还缺 clone/unrefer，CounterpartyLookup 留有远程回退。已有 CounterpartyLockIsolationTest 只覆盖普通创建和已准备的 ID，没有覆盖这些入口，也没有阻塞数据库健康检查、目录刷新、结果回写及日志输出。漏项来自审查和测试范围不完整，不是锁内做这些 I/O 有业务必要性。

## 下一步设计与验证边界

1. 先统一所有入口的锁外依赖准备，去掉隐式远程回退；群路由目录、CRM、资料及用户目录一起检查。
2. 把数据库写入、恢复和有序事件输出从共享内存监视器分离。现有 store 使用同一写连接，不能简单去掉 synchronized 后并发共用事务；需要明确单写者或更细粒度事务方案。
3. 验证外部 CRM/数据库/输出阻塞时，无关查询继续推进；同时覆盖 clone/unrefer、QT 群重复、同业务键去重、计算过期结果、事务回滚与故障恢复、事件序号连续。
4. 在真实链路通过后，再按用户既有授权和逐档确认原则进行并发压测；记录请求延迟、锁等待、持锁时间和队列长度。不能用本次静态审查替代性能结果。

状态：文档规则已落实；产品问题未修复，未发送源码包；QA 技术说明与后续整改交付待同步。
