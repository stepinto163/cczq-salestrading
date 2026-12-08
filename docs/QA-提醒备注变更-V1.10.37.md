# Notification备注变更去重 V1.10.37

## 修改范围

仅修改最新主线NotificationSvr，基于已交付V1.10.35的f1a84e90（QA已合并到rel_1.0.0的1e9f560/#11）。全局前序交付V1.10.36为QtIntake，本次不是旧生产hotfix分支。

- 备注及伴随的revision、updatedBy、updateTime、quoteTime、priceCalculationTime变化：更新内存来源报价和消费序列，不重算、不落库、不新建提醒、不重置已读。
- 其他字段默认参与比较：价格、报量、方向、券码、归属人、机构/联系人、标签、清算速度/日期、状态及换算结果等保持原规则；新增未知字段也不会被默认忽略。
- 提醒身份沿用最近一次有效内容版本。改价后改回仍产生新实例，不把历史相同价格误当重复。提醒快照保留有效内容发生时的版本和时间，实际来源缓存保留最新报价版本。
- 同档位行情只更新版本/时间时不重复计算；报价与行情先后到达均覆盖。旧行情仅在已证明是备注变化的版本范围内可用，真正改价、改量和未来版本仍不能混用。
- 有效内容签名及版本保存在已有notifications.payload的内部字段_quoteNotificationInputs，用于服务恢复；不新增表。内部字段从查询、视图和事件推送中移除，不改前端协议。首次接入旧记录时按原当前版本兼容建状态。
- 缓存只保存有效报价的固定大小签名/版本/时间；终态和全量恢复释放旧状态。保留已交付summary、ownerUserName、视图性能与已读推送逻辑。

不修改QuoteSvr/Common/Core/客户端、配置或POM。原非视图重算持久化路径及service锁未在本轮重新设计，不声明全系统无锁或无I/O。

## 验证结果

本机隔离真实PostgreSQL、JDK8：Common 27、Quote 13、Notification 41通过，共81通过；1项可选9800条性能样本跳过。新增7个组件用例，原业务矩阵扩展了关注/筛选/本人最优/对价四类备注回归。覆盖已读、后续重算、恢复、行情先后顺序、旧价格簿、业务字段变化、终态释放、旧载荷兼容和内部字段不外泄。Python断言自检6项通过，jar包含新增类。

512MB堆、2核、120秒独立看门狗，仅功能回归，没有压测。初次回环连接权限失败后已按授权重跑；旧矩阵两处仅增长版本的“编辑”输入改为真实报量变化，保留原业务断言。

真实网关尝试仍为TransportError，0业务调用成功，客户端/UI未验。本包是待QA真实链路回归的候选，不能作为端到端已验收版本。

## 合并与测试

在Notification工程根目录应用notificationsvr/change.patch，先git apply --check。也提供6个变更Java文件供核对，manifest记录基线和目标哈希。保留QA现场POM/Common版本、SalesDB配置和Jenkins；冲突以QA最新必要修改为准并回传。本次无需配置、数据库结构迁移或前端修改。

增量脚本：tests/verify_notification_remark.py。依赖Python3.9+及已发送V1.10.25、V1.10.27/V1.10.28纯Python网关测试工具和原账号配置；无C#、无新共享依赖，不发送整套测试集。

```bash
python verify_notification_remark.py --self-test
python verify_notification_remark.py --suite-dir /path/to/headless-tests --config /path/to/qa.json --account trader --quote-id QA专用报价ID --allow-qa-writes --report notification-remark-report.json
```

使用专用QA账号及其有效报价，已有关注/筛选/对价等提醒，同券提醒少于200条，测试期间不允许其他人编辑该报价；config.allowWrites=true。脚本调用真实接口：前提核对→标已读→只改备注并持续查询/监听→报量加1确认新提醒→恢复备注/报量和原已读状态、关闭视图。历史审计不会删除，不用于生产无痕测试。每个用例代码都说明目的、输入、期望；样本不足、超时或清理失败不报通过。恢复已读时间以实际重新标记时间为准。

QA请回传合并提交/构建号、脚本报告，并补验真实重启恢复及客户端没有重复弹窗、没有未读重置。此前V1.10.35的9800规模/UI未验事项仍保留，不被本轮小样本替代。
