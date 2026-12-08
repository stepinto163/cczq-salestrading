# Notification视图查询热修复 V1.10.34（12月4日生产hotfix基线）

## 合并对象与状态

用户明确要求继续改12月4日生产hotfix，不在最新产品主线改。本包前序全局交付版本为V1.10.33（地区目录独立交付），但代码父基线是V1.10.31的 `e8670cdcb578f608fc3d8a23ba21a24f3bf6b296`，向前追溯到12月4日 `a711af67`。对应QA邮件1385的Notification `rel_1.0.0_hotfix_20261208 / b5968fe`。本方分支 `codex/notification-hotfix-20261204`，目标提交及文件哈希见manifest。

这是待QA真实接口/UI验收的源码候选。不是最新V30/V32的累计替换包，不将summary/ownerUserName新功能倒灌旧生产基线。请勿直接覆盖QA最新 `rel_1.0.0` 主线。最新分支回合并另行验证。

仅改Notification的3个产品Java文件和新增1个Java回归文件，另附本次增量Python脚本。Common/Core/Quote/客户端、数据库表、连接文件、POM及Jenkins配置不改。沿用QA当前hotfix依赖与构建版本，保留QA现场SalesDBConfig.ini、sales_trading及日志合流配置。

## 修改及原因

原路径每次view.open/query都全量筛选、排序、深拷贝9800行，initialize再逐行递归JSON哈希，viewResult求总数还会再select一次；同一service锁与数据库写入、重算共用，200条分页不能限制此前计算量。

1. 引入已提交状态的只读通知目录，按用户分桶、预排更新时间倒序/通知编号升序；未变化用户复用顺序。快照包含报价/分组目录的浅拷贝，通知只在行对象被替换时构建一次可见副本和完整内容哈希。
2. 视图使用已有ViewPage版本接口，不再每次全量JSON哈希；版本包含readTime、展示字段、原因等，未偷换为contentToken。翻页复用匹配集合，只复制本页，totalCount直接取匹配数。无筛选时仍检查关联报价存在，不补齐每条报价的全部基础字段。
3. 同轮推送内，同用户同条件共用一次匹配结果；只复制变更行。保留完整匹配集合的upsertIds/removeIds语义，不只推当前页。报价/分组/资料变化重新判断匹配，即使没有新的通知事件。
4. stream/view请求读取已提交快照，使用各自会话锁维护页码和推送序列，不再获取service业务锁或调用ensureConnected。连接恢复检查仍由原后台tick执行；非视图写操作保留原事务语义。ProtocolBoundary响应转换移出业务/会话锁。
5. 每个会话在同一锁下切换其快照及推送版本，避免查询先看见新目录、继而吞掉尚未处理的推送。心跳/重连序列使用相同会话锁；输出交给原publisher前释放会话锁。未就绪仍1009，重连仍RESET，不返回假空列表。

对外接口、字段、分页排序、已读及推送主题均不变，前端无需修改。只读请求可以与尚未提交的写事务并行，看到的是最后已发布、已提交状态，不会看到半笔写入。

## 实际验证

- JDK8、隔离PostgreSQL：Notification 29项通过；Common 176项通过、1项原有条件跳过；Jar构建成功。包括分页/空页/同时间排序、已读三视图增删、无变化不重复推送、他人隔离、分组删除RESET、快照不被应答污染、同条件视图共享选择、持业务锁期间view.open/query继续成功且无DB连接探测。既有增量计算、Refer、读状态恢复、来源缓冲及日志回归保留。
- 用户授权的单进程单用户短测：9800条构造通知、pageSize200、JVM512MB、2个逻辑CPU、独立120秒看门狗。一次打开16.53ms；五次查询3.76～14.87ms。相同进程还原旧版两次select加全量hash为452.65ms。这是组件算法测量，**不是生产3586ms请求的完整重放或网关P95**，未做30用户压测。
- Python脚本6项自检通过。真实本机Gateway再次尝试仍TransportError，无接口调用成功，无业务写入；因此真实端到端、生产数据及同事客户端页面未验。
- 初次受限运行被本机网络权限阻断；之后授权本机连接并通过。新增回归最初的构造trigger漏了alertKey，补齐测试夹具后通过；没有通过放宽产品校验绕过。测试库已停止，未改QA/生产配置。

准确报告与构建范围见附件test-results；不要把组件测试当客户端验收。

## 合并步骤

1. 在QA旧生产hotfix分支核对V31已合并，保存当前提交及构建号。不要在最新含summary/ownerUserName的分支直接套本补丁。
2. `notificationsvr/change.patch` 为相对于Notification工程根目录的增量补丁。先运行 `git apply --check <补丁路径>`，无冲突再应用；changed-files为完整对应文件，用于逐文件比对。若基线或同事代码有冲突，保留QA现有必要改动，先回传差异，勿整文件强行覆盖。
3. 正常走QA现有hotfix Jenkins构建；本包没有新配置、表或依赖，不用手动复制example。确认新NotificationViewSnapshot类进入jar，沿用QA现有hotfix Common。
4. 正式配置启动READY后执行下列脚本，再验收真实Quote→Notification→Gateway→客户端链路。QA通过前不标记生产验收完成。

## 增量Python运行

脚本 `tests/verify_notification_view_hotfix.py`，Python3标准库；复用已发送V25并叠加V27/V28的纯Python `headless-tests/cgws_ficc_tests/transport.py` / `gateway_wire.py`及现场账号配置。没有C#，没有新增共享测试依赖。本包不重复发送整套219例。

```text
python tests/verify_notification_view_hotfix.py --self-test
python tests/verify_notification_view_hotfix.py --suite-dir E:/existing/headless-tests --config E:/existing/headless-tests/config.local.json --account trader --minimum-total 9000 --max-latency-ms 1000 --report notification-view-wuyue.json
```

账号键需对应有约9800条通知的QA用户，已有配置包含Gateway和登录账号。不要提交账号配置。脚本代码在每组用例处标明目的/输入/期望，依次检查流、空筛选首200行、重复查询、第二页/越界页、50行页、READ/UNREAD和超页错误，最后关闭自己创建的临时视图；不创建报价、不写已读。读取不足9000条标BLOCKED，不用空账号几十毫秒代替大账号结果。若只做功能冒烟，可显式设 `--minimum-total 0`，这不能作为规模验收。9组只读场景不是并发压测。

Java回归沿用QA Maven及隔离测试库参数：

```text
mvn -Dtest=NotificationViewHotfixTest,NotificationIncrementalTest,NotificationIncrementalLegacyTest,NotificationGroupFilterTest,NotificationComparisonTest,NotificationSourceBufferTest,NotificationRequestLoggingTest test
```

PG变量同V31：FICC_TEST_PG_URL/FICC_TEST_PG_USER/FICC_TEST_PG_PASSWORD。只能指向隔离测试库，测试会建/删自己的schema；未配置会跳过。9800条单用户样本额外需显式 `FICC_VIEW_SINGLE_SAMPLE=1`，常规回归默认跳过该短测。

## QA须回传与剩余限制

- wuyue同参数真实接口报告；自然推送同时打开/翻页，序列连续、无漏行/重复；实际已读/取消已读、Refer/Unrefer、共享分组变化、另一个用户隔离、重连后恢复；客户端缓存与页面一致。
- 回传hotfix提交、构建/包哈希、部署状态、脚本报告和页面结果。SMTP发送不等于合并或验收。
- 本次解除的是stream/view读请求等待service持久化锁，并去掉全量复制/哈希热点。旧版read、preference.save、recompute及event/state查询仍有业务锁和同步数据库路径，不能称为所有I/O或所有锁问题解决。
- 快照仍需线性整理目录，变化用户仍需排序，推送仍比较匹配集合的轻量版本；复杂筛选继续沿用现有Core/资料路径。本次没有承诺所有规模O(1)、100用户容量、数据库故障下全部写操作无阻塞或长期内存无增长。快照增加可见行副本，未变行复用，长期内存仍需QA观察。
- 其他历史未验事项保留台账；地区树已以V1.10.33独立交付，不混入本次用户指定的旧生产hotfix；其QA验收仍独立跟踪。
