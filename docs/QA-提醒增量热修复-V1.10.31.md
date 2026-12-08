# V1.10.31：12月4日基线的 NotificationSvr 增量计算候选

## 范围与基线

用户要求先修12月4日版本，用于紧急上线评估。本包只修改 NotificationSvr；不更新 QuoteSvr、Common、Core、数据库结构或前端，不夹带 V29 summary、V30 ownerUserName。

- 发布序列：前序已发送 V1.10.30，本次 V1.10.31；发布编号不是产品依赖链。
- 适用源码基线：`a711af678632571c2d6eb569199e12322a331ac5`（12月4日/V16所在仓库基线），分支 `codex/notification-hotfix-20261204`。
- 目标提交、组件文件基线/目标 SHA256 见 manifest。**这是旧基线的独立热修复，不是 V30 累计版，也不能直接覆盖 QA 当前 V30 目录。**
- QA回邮1358类级比对确认的是生产 QuoteSvr；尚未独立确认生产 NotificationSvr jar对应源码。请先用 manifest 核对实际12月4日 Notification 源码，再在该发布分支执行 `git apply --check notificationsvr/change.patch`；有差异先报告，不强制覆盖。
- 沿用12月4日真实部署的 Common/Core/基础包依赖；构建时核实依赖版本与实际jar来源，避免同名 SNAPSHOT 解析为最新内容。包内不重发未修改依赖，也不混入生产凭据。

## 改了什么

1. 维护按券的有效报价索引、按用户/券/来源报价的活动提醒索引。单笔报价只重算相关券和配对；终态事件仍按原序列处理，移除对应提醒。
2. 价格推送只重算相关券的普通提醒，不重新枚举与价格簿无关的对价配对；共享分组/个人偏好变化只重算相关用户。
3. 比较提醒内容时保留内容版本、原因和触发快照的完整相等判断，减少重复JSON序列化/散列；提醒ID、alertKey、已读标识的散列算法不变。同一版本补展示字段仍更新列表、不重复弹窗。
4. 无实际差异不打开提醒写入事务。实际新增/更新/移除保留原事务、已读和发布顺序，没有把入队冒充保存成功。
5. 输入缓冲同时限制数量和序列化负载字节数，溢出明确失效并恢复；一个恢复周期内不因每条拒收无限增加generation。新增队列水位/拒收次数和失效原因日志。
6. 消费循环检查generation及就绪状态，并设置每轮数量/时间预算；时间预算在事件之间检查，不会中断一个慢事件。

首次启动/重连恢复仍全量重建，配对数量的业务语义不变。**此热修复没有完成旧版全局锁与同步I/O的整体整改**：实际变化的事务/已读查询、部分输出及查询仍走原流程；外部库变慢时的隔离、首次大快照耗时、长期内存/吞吐和HA未验收。不得据此宣称全部锁竞争或1009根因已经消除。Quote侧既有同步查询/CRM/资料刷新风险仍为独立待办。

## 自动部署配置

已同时写入源码 `config/service.properties` 和 Salt 模板，Jenkins正常部署生成，无需复制example或手工建文件：

```properties
notification.source.queueCapacity=1024
notification.source.queueMaxBytes=67108864
notification.source.maxEventsPerTick=128
notification.source.drainBudgetMillis=25
```

字节上限按UTF-8序列化负载计数，不是JVM堆上限。数量合法范围1..65536，字节范围1KiB..1GiB，轮次事件1..65536，预算1..1000ms；非法配置启动失败。增大缓冲不能替代消除重复计算。日志检索 `SOURCE_SYNC`，原因包括 `CONNECTED`、`DISCONNECTED`、`QUEUE_OVERFLOW`、`EVENT_GAP`、`RESTORE_OR_PROCESS_FAILURE`；`peak/peakBytes/rejected`为进程累计指标，原因字段记录最近一次失效原因。

## 实际验证及限制

- 最终Notification全部22项JUnit通过，0失败/0跳过；未改源码的Common回归177项，176通过、1项现场CRM依赖用例跳过。此前20项定向回归也通过。其中复用旧业务矩阵324项检查、工作集9项、数据库/源恢复16项检查；这些包含在JUnit数量内，不是新增349个端到端用例。
- 新增6项小型隔离PG业务回归：价格不重配/不开事务、报价修改只重算相关配对、换券/终态、同版本展示更新、已读恢复、创建后撤回事件不丢；另有3项缓冲边界测试。增量结果与显式全量重算核对。
- 7项Python检查器自测通过。真实GW登录尝试受阻，报告 `BLOCKED/TransportError`，未发业务写入。
- 本机官方POM依赖无法完全离线复现，使用临时reactor描述让原版Common源码与Notification一起编译，JDK8/Maven3.9.16；产品POM未改。正式Jenkins依赖解析/产物/启动仍须QA验证。临时POM不交付。
- 两条12月4日旧日志测试期待独立DPS文件，与该基线实际主日志归并配置不一致，先前运行失败。最终仅补入既有测试断言修正（来源69ab5c94中的NotificationRequestLoggingTest，与12月5日已确认的合流约定一致），检查主文件正文、控制台无正文和无重复输出；不修改日志配置、内容策略或运行代码。修正后全部22项Notification测试及package通过。
- 本机Ubuntu可访问，但原STC库55433绑定被Windows拒绝，既有启动脚本执行失败；Gateway28600不可用。没有改用模拟服务冒充端到端，没有执行压力测试、生产操作或UI验收。隔离测试PG已经停止。

**本包为待QA端到端验收的候选源码，不是可直接认定验收通过的生产包。**

## QA增量Python测试

只新增 `tests/verify_notification_incremental.py`，Python3标准库；复用此前已发送V25并叠加V27/V28的 `headless-tests/cgws_ficc_tests/transport.py`、`gateway_wire.py` 与现场 `config.local.json`，无需C#桥接。测试工具版本与服务版本独立，不要求服务升级V25/V30。没有新增共享测试依赖或客户端源码。

```powershell
python tests/verify_notification_incremental.py --self-test
python tests/verify_notification_incremental.py --suite-dir E:/existing/headless-tests --config E:/existing/headless-tests/config.local.json --account trader --seconds 30 --report notification-hotfix-trader.json
python tests/verify_notification_incremental.py --suite-dir E:/existing/headless-tests --config E:/existing/headless-tests/config.local.json --account observer --seconds 30 --report notification-hotfix-observer.json
```

路径替换为QA已有测试目录，账号键使用现场配置。脚本真实登录、开订阅/提醒视图，最多每5秒查询一次首50行，检查1009/业务失败、页数据对应、重复行和对价同券/反向/不同所有者；结束关闭视图。不开报价、不修改偏好/已读。缺对价样本为BLOCKED，无推送标为NOT_EXERCISED；PASS_READ_ONLY只表示这段只读检查，不表示下面用例已经验收。

Java定向测试在**隔离测试库**运行，设置 `FICC_TEST_PG_URL/FICC_TEST_PG_USER/FICC_TEST_PG_PASSWORD` 后，沿用QA的JDK8/Maven依赖，Notification工程运行：

```text
mvn -Dtest=NotificationIncrementalTest,NotificationSourceBufferTest,NotificationComparisonTest,NotificationGroupFilterTest,NotificationIncrementalLegacyTest,NotificationRequestLoggingTest test
```

测试会创建/删除自己的ficc测试schema并终止自己的一条隔离数据库连接，禁止指向生产库。未设置PG变量会跳过PG用例，须核对报告，不能把跳过当通过。

## 上线前须补的真实链路验收

1. 正式Jenkins构建，核对新类入jar、渲染配置及启动READY。保留旧jar/配置以便按既有流程回退，不同时放在classpath加载目录。
2. 使用已有824报价复现场景，不删除QA报价、不增加压测负荷：自然价格推送期间提醒查询持续可用，观察 `SOURCE_SYNC`、水位和generation是否稳定。
3. 两账号通过真实Quote→Notification→Gateway→同事客户端链路：新增/修改/Refer/Unrefer、改用户偏好和共享筛选组；相关提醒正确新增/更新/移除，无关券不变。截图/缓存/请求应答证据由QA提供。
4. 标记已读后无关报价和价格变化不复活；同版本换算字段更新列表不重复弹窗；快速新增后撤回不能静默吞掉已产生的事件。
5. 受控重启/断线恢复后数据与已读一致；序列缺口明确恢复，不返回假空列表。检查缓冲超限诊断与恢复，不强制生产造溢出。
6. 外部依赖慢/超时、首次恢复与长时间自然运行待验证；未完成不得宣称已解决所有锁竞争。请回传提交、构建号、jar/依赖哈希、配置、接口报告和UI验收结果。

## 其他交付与待办

V29/V30及V26 SQL打包修复已由QA回邮1379确认合并/部署，但接口/UI仍未验。本包不回滚QA已有这些修改；请在独立12月4日发布分支评估紧急上线。最新分支增量尝试因用户要求改旧版而暂停，后续需单独回合并验证。Parser、BaseSvr、QtIntake、Core及前端本轮无改动；旧任务未验项继续保留。产品源码仅本地提交，没有推送产品开发分支或部署生产。
