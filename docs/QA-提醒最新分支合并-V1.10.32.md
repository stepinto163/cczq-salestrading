# V1.10.32：Notification热修复合并至最新V30主线

用户要求将V31旧基线修复合并到最新分支后发QA。本包以本地V30交付基线0cd60280（产品69ab5c94）为基础，分支codex/notification-latest-20261208，合并V31的7d3f1c36/e8670cdc中Notification增量计算、缓冲和恢复逻辑，保留V29 summary、V30 ownerUserName及已有日志合流测试。前序发布V31，产品适用基线V30；不要把本包应用到旧版hotfix分支。

## QA基线和配置差异

已核对回邮UID1321041385：QA的V31在rel_1.0.0_hotfix_20261208/b5968fe，主线rel_1.0.0仍V30/561596f。本次应合并到最新主线，依赖主线Common4262080/V30，不能沿用12/2 hotfix Common，否则缺少姓名/统计能力。Common/Quote源码本次没有修改，不重复发它们；QA已有Quote078b528的SQL打包修复必须保留。

QA保留SalesDBConfig.ini、sales_trading和原日志断言是正确处理，本次不要求改回本地旧路径。此前本方关于DBPoolConfig.ini的说明只反映本地源码，不能视为现场配置。QA回邮称日志断言不同，但本地V31最终包的测试已是合流断言，具体文件差异尚未取得原件，不据此改QA现有测试。

## 合并步骤

1. 在QA最新Notification主线检查并应用 `notificationsvr/change.patch`；此补丁**只含Java代码和测试，不含连接配置**。已有共享文件按manifest基线哈希核对，有QA差异先做三方/语义合并，不能强制覆盖。
2. 执行以下Python配置合并辅助工具，保留所有原值，只在Notification源码和Salt service.properties补齐缺失的4个notification.source键。已配置的自定义值保持不变；重复键会报错。先预览再应用，之后由既有Jenkins/Salt生成部署配置：

```text
python tools/merge_notification_source_config.py --root /实际路径/Notification源码
python tools/merge_notification_source_config.py --root /实际路径/Notification源码 --apply
```

默认补充queueCapacity=1024、queueMaxBytes=67108864、maxEventsPerTick=128、drainBudgetMillis=25。不得覆盖QA的dbpool.cfg/db.schema；包内config文件仅为本地差异参考，禁止整文件覆盖现场。序列化字节不等于实际堆内存。

3. 使用最新主线Common依赖构建Notification；检查仅一个正确版本Common、Notification jar含新类及OwnerNameProjection兼容，启动后检查SOURCE_SYNC READY。保留旧版热修复产物独立用于旧基线，不混用版本；不在本次自动部署生产。

## 行为和姓名字段

- 按受影响券/用户/报价重算；价格变化不重建所有对价配对，无差异不写事务；缓冲满明确失效恢复并打印原因、水位。首次恢复仍全量，原同步I/O/锁的完整整改仍待后续。
- 提醒查询、分页、推送保持summary。ownerUserName在notifications[].triggers[].quotes[]的每笔快照中，根据ownerUserId读取STC用户目录缓存，优先name、再username、未命中null。它是长城归属交易员，不是对手contactName，也不是提醒接收人。
- 查询统一经NotificationService.handle投影，推送经NotificationResource.publishThrough投影；不回写报价/提醒存储、不逐笔查库。只改目录姓名不立即广播全量提醒，后续查询或业务推送带新值。

## 实际验证

- 57项定向组件回归全通过，无跳过：Common27、Quote4、Notification全部26。包含既有矩阵324、工作集9、恢复16检查（包含在组件测试中，不另算端到端用例）。新增组合回归验证Refer后summary从2券降至1券、姓名仍正确且未污染源报价。
- 组合用例首轮漏requestId而被原校验拒绝，补测试请求后通过，未改产品校验。本次以报告57项为准。
- Python只读脚本7项自测，配置合并5项自测通过；源码/Salt双配置及QA SalesDBConfig.ini/sales_trading和自定义值保留已检查。jar本机临时reactor构建成功，正式产品POM未修改；正式Jenkins依赖解析仍由QA确认。
- 本机真实STC库/Gateway仍受之前端口绑定问题阻塞，未完成真实GW、同事客户端缓存/UI、生产、长期/HA或压力验收。QA1385只证明旧版hotfix服务启动与观察窗口日志，没有执行接口脚本/UI；不能转为最新主线验收。

## 本次增量Python测试

随包tests/verify_notification_incremental.py与V31相同，保留SHA256便于核对，不重发整套测试。依赖已发送V25+V27/V28纯Pythonheadless-tests及QA现有config.local.json，无C#桥接/新依赖。配置工具为本次新增，纯标准库。

```text
python tests/verify_notification_incremental.py --self-test
python tools/merge_notification_source_config.py --self-test
python tests/verify_notification_incremental.py --suite-dir /已有/headless-tests --config /已有/config.local.json --account trader --seconds 30 --report notification-mainline.json
```

只读脚本登录、查询首50行并短时订阅，检查1009/业务失败、分页对应、重复和对价配对；不写报价/偏好/已读、不查数据库。缺对价样本BLOCKED，无推送NOT_EXERCISED，PASS_READ_ONLY不代表完整业务或长期性能验收。使用未在客户端在线的测试账号，避免同账号互踢。

QA请在自然报价场景验证查询可用性、实际新增/修改/Refer/Unrefer、已读、跨用户、共享分组、重连，以及统计和姓名的真实查询/推送/页面结果。回传主线合并提交、正式构建/部署号、接口报告和UI结论。SMTP接受不代表合并或验收。

所有本轮授权改动已包含：旧版热修复移植、最新功能兼容测试、配置保留工具和说明。原暂停的最新分支草稿已由本次验证后的干净分支替代，不另行交付旧草稿；前端、Parser、Base、QtIntake、Core无本轮修改，其他历史待办不因此关闭。
