# Notification视图优化合并最新分支 V1.10.35

## 基线与合并范围

按用户要求，将V1.10.34的12月4日生产hotfix修复移植到最新产品分支。全局前序版本V34；本次源码父基线为V33 `112e6bdb662f1c8fc50cb4c078c33b09be192840`，其中Notification本体与V32 `b1cf6ed0`一致。对应QA Notification `rel_1.0.0 / e66e9e9`，不是旧hotfix `e9aabf5`。

本方分支 `codex/notification-view-latest-20261208`，修复来源 `dc992050`；目标提交见manifest。仅交付Notification的3份产品Java及3份测试差异，另附增量Python。Common/Core/Quote/客户端、数据库表、POM和部署配置均未改。V33 Quote地区目录代码在父分支保留，不重复夹带打包。

**请合入最新主线并使用主线依赖，不能把本包套在旧生产hotfix分支。** QA1391回邮确认当前唯一Notification实例被V34旧hotfix覆盖，暂时没有summary/ownerUserName；本次需正常构建、部署最新主线Notification，并配套原V30主线Common（4262080 / 0.1.1-SNAPSHOT）。保留QA自己的POM、SalesDBConfig.ini、sales_trading、日志合流及现有Jenkins配置；不要混装旧hotfix Common和主线Common。

## 保留的功能和适配

- 保留V34按用户只读目录、变化行版本、当前页复制、同条件匹配共享；stream/view使用会话锁，不再等待service持久化锁或在请求中探测DB，响应转换锁外。事务成功及RESET语义不变。
- 最新Common的统计视图禁止直接用纯版本API替代完整行更新。本次不改Common，而在Notification匹配快照中使用原ViewSummaryAccumulator和原NotificationViewSummary.sides口径。行方向在行变化时缓存，匹配集合计算完整summary，翻页复用；查询view.summary和推送views[].summary均保留。不是仅统计当前页。
- 保留查询handle和原Resource发布出口的ownerUserName投影。姓名不存入通知目录，不污染源报价；姓名目录刷新后，复用视图仍返回新姓名。
- 原排序、分页、全匹配集upsert/remove、已读/未读、同券双边统计与分组失效行为不变，前端无需修改。

## 验证与限制

- 本机JDK8+真实隔离PostgreSQL：75项定向组件测试，74通过、1跳过。Common27、Quote13、Notification34通过；跳过的是明确需要开关的9800条性能样本，本轮未重新压测。构建成功，新目录类已进入jar。
- 继承原增量/恢复/已读/分组/分页/锁隔离回归，并补全匹配集统计与pageSize1、实际目录增量推送中的姓名/summary、无价改有价、取消匹配、姓名刷新不重建行版本、返回统计不污染缓存等验证。
- Python9项自检通过；脚本在每组用例写明目的/输入/期望，新增summary和ownerUserName检查。真实本机Gateway再次尝试仍TransportError、零业务接口成功，客户端缓存/UI及QA大账号规模未验。
- 本包为待QA真实链路验收的源码候选。不能将V34的旧基线组件时延或空账号只读结果当作本版9800条端到端验收。
- V34原边界保留：read/preference.save/recompute和非视图query/state/event仍有同步DB与业务锁；本次没有改写事务成功语义，也未宣称所有I/O整改完毕。目录仍有线性整理/变化用户排序/匹配计算成本，长期内存及并发待测。

## QA合并与验证

1. 在Notification `rel_1.0.0 / e66e9e9` 主线核对manifest基线哈希；从工程根目录 `git apply --check <notificationsvr/change.patch>` 后应用。changed-files为对应完整文件，仅辅助比对；如QA有后续必要改动，保留现场改动并回传冲突，勿整文件覆盖。
2. 由现有Jenkins生成主线包并部署，保留目录备份，确认主线Common依赖唯一、新类入jar、服务READY。V34旧hotfix独立保留，不复用其发布号或产物。
3. 复用此前V25+V27/V28的纯Python传输及现场账号配置，无C#、无新共享依赖，不发送整套测试集：

```text
python tests/verify_notification_view_hotfix.py --self-test
python tests/verify_notification_view_hotfix.py --suite-dir E:/existing/headless-tests --config E:/existing/headless-tests/config.local.json --account trader --minimum-total 9000 --max-latency-ms 1000 --report notification-view-mainline.json
```

脚本只读业务，自动关闭自己开的临时视图；检查流、首200行、重复查询、第二页/空页、50行页、READ/UNREAD、1001页大小拒绝，以及每次查询/已观察UPDATE中的统计与姓名字段。默认不足9000条标BLOCKED；空账号仅做功能冒烟时可显式设 `--minimum-total 0`，但姓名/非空统计和大数据性能仍未覆盖。主线必需summary，若误跑在V34旧hotfix应失败，不能去掉断言凑通过。

4. 用受影响账号/客户端补自然推送并行翻页、已读/取消已读、Refer/Unrefer、共享分组、两用户隔离、重连、缓存与页面；核对全匹配统计及报价快照姓名。回传主线提交、构建、包哈希、接口报告及UI结果。
5. Java用例需隔离库的FICC_TEST_PG_URL/FICC_TEST_PG_USER/FICC_TEST_PG_PASSWORD；未设置会跳过。测试建删自己的schema，勿指向生产。定向集合包含NotificationViewHotfixTest、NotificationOwnerNameTest、NotificationViewSummaryTest及V32原回归。9800条单用户样本默认不运行，不能自动升级并发负载。

## 本次收到的QA回邮

- UID1390：V33 Quote e4e0bfa/#14已合并部署，只读地区目录及旧接口通过，UI/负载未验；补确认V32 Notification e66e9e9/#10已合并部署，缺对价样本、UI未验。
- UID1391：V34旧hotfix e9aabf5/#4已合并部署，四个补丁文件哈希匹配；test2空账号只读检查符合预期，但报告BLOCKED_INSUFFICIENT_NOTIFICATIONS。9800条、推送状态类、UI及长期内存仍未验。QA报告老年代85.25%，仅作为后续观察线索，不能据此认定泄漏或健康。
- QA只有一套Notification实例，两分支不能同时宣称已部署可测。本次部署最新主线后，请明确记录实际运行分支/依赖；SMTP发送不代表QA已合并或验收。
