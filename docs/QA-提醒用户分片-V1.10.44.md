# V1.10.44 Notification 用户分片交付

前序统一发布为 V1.10.43（只读Python客户端，邮件1321041434）；Notification上次本方交付为V1.10.42。此次采用QA邮件1321041432的8fb260c分线程实现，原版先独立导入8eac61eb，再完成运行适配d6020364，已合入本地主目录main。完整组件源码及相对QA原版补丁一起交付；不是其他服务的累计升级包。

## 最终行为

- 每个用户独立业务线程、状态、递增事件流水和网络输出线程；用户A慢，不要求用户B等A计算完。同一用户命令有序，报价变化可以合并中间态，最终提醒必须正确。
- 来源线程只维护共享的不可变报价/价格输入；用户线程分批生成、应用和输出，默认每批最多32行或约3毫秒计算预算。局部变化只检查受影响提醒，不删除其他券。
- 查询、已读、偏好、视图都接入该用户状态。备注不重弹；新内容按原规则生成未读提醒；已读重试与请求冲突仍沿原逻辑处理。前端代码及其view/stream/read/preference协议不变。
- 数据库由独立线程合批，输出由用户网络线程执行。跨线程复制可变容器，不把任务先转JSON再解析；视图使用行版本，不反复对整行做哈希。正常事件不读数据库再发布。
- 日切按北京时间零点：昨日提醒退出当前列表、历史及偏好保留，新一天报价变化再生成。重启从已持久状态恢复，进程epoch改变，旧游标按原RESET流程重新同步。

## 补消息与数据库

新增`notification_user_events(user_id, sequence, payload)`及`notification_user_watermarks(user_id, stored_sequence, published_sequence)`。主键为用户加流水号，用户A的1与用户B的1互不冲突。旧`notification_events`保留，不把旧全局流水解释成某用户流水。

内部`ficc.notification.events`信封增加`userId`；每个用户分别维护连续的fromSequence/toSequence。内部`ficc.notification.state.query`与`ficc.notification.event.query`需带目标`userId`，仍校验内部调用权限；event.query还需epoch、afterSequence。不得用一个游标补所有用户。客户端收到的会话stream序号与原协议不变，无须修改前端。

启动按实际`db.schema`自动创建新表；无DDL权限则由DBA在该schema预建两表，定义见组件`deployment/sql/001-create-tables.sql`末尾。已有安装不要重新执行整个建库/改名脚本，不改现有schema名称。Jenkins/Salt仍自动生成配置，使用既有`$ATS_ROOT/control/DBPoolConfig.ini`，不要求手工复制example。

## 故障边界与配置

沿用用户已批准的性能取舍：成功应答、内存可见和推送可能早于落库。数据库失败保留原批重试；队满暂停后续提醒变更，写请求明确1009，查询读取当前内存。来源超出既有缓冲后明确告警并恢复最终状态，不保证补出每个中间变化。崩溃可能丢失未落库尾部，不能称为持久化exactly-once。

| 配置 | 本包值及作用 |
|---|---|
| notification.commit.asyncPersist | true，分片模式必须启用；false明确启动失败 |
| notification.commit.asyncCapacity | 512，落库排队项上限 |
| notification.commit.asyncMaxBytes | 67108864，落库对象保守估算预算 |
| notification.commit.asyncRetryMillis | 100，故障重试间隔 |
| notification.commit.maxBytes | 134217728，全体用户输出预算 |
| notification.receipt.maxEntries / maxBytes | 10000 / 33554432，有界回执工作集 |
| notification.compute.threads / commit.capacity | 保留旧配置兼容键，本运行模式不再用它们设全局计算池或轮次屏障 |

每用户命令队列128项、输出最多8个排队批次；一个用户的网络故障保留其队首重试。达到全局内存预算时仍有背压，不承诺无限吞吐。用户线程随服务存活，当前未实现空闲线程回收。查看`NOTIFICATION_SHARD_STORAGE`、`NOTIFICATION_USER_OUTPUT`、`NOTIFICATION_USER`及既有`SOURCE_SYNC`日志；READY后个别用户初始计算未完成时其请求仍可能1009。

## 实际验证

证据：`docs/test-results/notification-user-shards-20261211.json`。

| 同机组件负载 | QA原版平均/P95 | 整合版平均/P95 |
|---|---:|---:|
| 200 TPS × 5秒 | 1.222 / 1.497 ms | 0.438 / 0.861 ms |
| 400 TPS × 5秒 | 0.933 / 1.597 ms | 0.454 / 0.977 ms |

均为10用户、120券、6000条初始提醒、1GiB堆/2个JVM可见CPU；同一观察器统计携带新报量的首次内部输出。最终状态均无缺失；最终整合版两档结束落库队列均为0，无重试。短测存在运行波动，不能外推全天吞吐。

- 隔离PG组件回归118项：116通过、2可选跳过。覆盖独立用户流水、局部更新、慢用户、数据库队满拒绝不改状态、回执、按用户补拉、快照隔离、日切与重启纪元。
- 真实网关8项业务回归、6项生命周期检查通过；两账号推送通过。30独立账号、2券、900条活跃提醒、10秒478次更新，900/900最终配对推送到齐；请求发出至全部配对到齐P95 **164.55ms**、最大165.38ms；0缺口、倒序、重复帧和重置。真实推送指标与内部首包指标分开报告。
- 真实非空提醒重启恢复通过：约14.21秒完成重启及核对，提醒ID、A已读与B未读保留。
- 本机Notification最大堆3GiB；30专用账号删除，测试报价已Refer、设置恢复，隔离服务和看门狗停止。历史记录保留在隔离库，未写DM/IBOR。
- 未验：UI、真实墙钟零点、跨机HA、全天堆、持续1k、9000条真实网关订阅。组件日切不是实际跨零点；本包仍需QA合并后验收，不直接部署生产。

## 增量Python运行

本包只新增两个纯Python脚本；不含C#。依赖沿用已发送V1.10.42的`verify_notification_parallel.py`，以及V1.10.25、V1.10.27/V1.10.28修正后的`cgws_ficc_tests.transport`、既有Python依赖和账号配置。各用例代码写明目的、输入、预期；不用手工补基础字段。

配置仍使用既有`gateway`、`accounts`和`allowWrites=true`结构，至少两个独立测试账号。脚本会创建报价并留下历史，只用于隔离/QA，不能当作生产无痕测试。使用外部超时/内存看门狗，服务堆不超过4GiB；从两账号开始，不能同时跑多份压测。

```bash
python3 tests/verify_notification_lifecycle.py --base-script /path/verify_notification_parallel.py --suite-dir /path/headless-tests --config /path/qa.local.json --accounts trader,observer --bonds 240001.IB --allow-qa-writes --report lifecycle.json

python3 tests/verify_notification_final_state.py --base-script /path/verify_notification_parallel.py --suite-dir /path/headless-tests --config /path/qa.local.json --accounts trader,observer --bonds 240001.IB --seconds 2 --interval-ms 650 --allow-qa-writes --report push-small.json
```

30用户使用已配置的`load1,...,load30`全部账号别名，`--seconds 10 --bonds 240001.IB,240210.IB`；券码应换成QA真实可交易样本，不虚构资料。成功标准同时看`functionalStatus`、`performanceStatus`、`missingUpdatePairDeliveries=0`和协议计数，不能只看create/update响应时间。

只读重启/日切检查：先用lifecycle脚本`--mode capture --checkpoint before.json`保存非空提醒，再实际重启或跨北京时间零点后执行`--mode check-restart`或`--mode check-midnight`，仍需相同两账号、配置及报告路径。不要手改数据库时间模拟真实日切，也不要用空集宣称恢复通过。

请回传合并提交、构建号、真实功能/推送结果、启动与异步积压状态。QA已有较新代码须逐项合并，不整目录覆盖。此次不包含前端、Common/Core、Quote、Parser或QtIntake修改；它们既有已发送版本保留。QT trace与V2需求仍待单独讨论。
