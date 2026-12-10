# Notification V1.10.42 客户端订阅推送重测

2026-12-10。用户要求按订阅推送重测，服务仍为a95c87f7；只新增Python测试，未修改服务/客户端。本轮未开启JFR。

## 结果

30独立用户、2券、900活跃提醒，10秒固定节奏，每用户两次修改间隔650ms。471次改价，对应14130个“更新—接收用户—配对”目标全部收到，未发现流序号重复、缺口、倒序或报量倒序。目标数不是网络报文数，一条报文可携带多条提醒。

| 指标 | P50 | P95 | P99 | 最大 |
|---|---:|---:|---:|---:|
| 请求发出→首个目标配对收到 | 6357.78ms | 11637.32ms | 12171.30ms | 12326.56ms |
| 请求发出→全部目标配对收到 | 6378.19ms | **11650.47ms** | 12184.31ms | **12339.94ms** |
| 改价接口成功响应 | 4.14ms | 26.92ms | 41.82ms | 50.63ms |

- 最后一次改价成功响应→最后一个预期目标推送收到：**12336.87ms**。
- 所有发压线程结束→最后一个目标收到：11686.77ms。线程结束前有650ms节奏等待，所以不同于最后一次响应时刻。
- 回调入口→收集线程解析P95 0.26ms、最大3.92ms，峰值缓冲约62KB。上表使用回调入口时间，不使用解析完成或drain时间。
- 双用户小测8次改价、16目标全部到达，全部配对延迟最大96.77ms。首次启动前置1009失败，补有界只读就绪等待后重跑；失败保留。
- **功能完整性通过，推送P95低于1秒的性能目标失败。** 原运行报告status=PASS只表示功能断言；最终脚本显式分离functionalStatus/performanceStatus，超标返回PERFORMANCE_FAILED。这项结果分类修正不改变采集时序。

## 计时与完整性

1. 按有效同事客户端顺序：stream.open→网关订阅ACK→view.open，再建数。初始配对也要求通过推送到齐。
2. 每个客户端在订阅回调入口记perf_counter_ns；同一进程单调时钟记录改价请求和成功响应，避免跨机时钟误差。入口位于网关外层协议解码之后、业务正文解析之前，不是网卡到包时刻。
3. 每次改量使用不重复递增报量，更新前登记全部反向报价对应的双方接收用户和配对；每个中间更新都必须到齐。合法后续消息再次携带同一报价，不当作传输重复。
4. 计时段不轮询notification.view.query、不混入已读负载；持续接收UPDATE/HEARTBEAT并校验流序号及报量顺序。全部到齐后，每用户一次查询校验服务端和推送缓存一致。
5. 计时结束后才清理，清理推送不计入延迟。用户订阅的是ficc.notification.report的客户端流，不是仅内部事件主题。

## 增量脚本

附件verify_notification_push_latency.py，依赖已发V1.10.42包中的tests/verify_notification_parallel.py及原纯Python套件cgws_ficc_tests.transport；无C#、无新共享依赖。每个用例源码含目的/输入/预期。

```bash
python3 verify_notification_push_latency.py --base-script /path/to/V42/tests/verify_notification_parallel.py --suite-dir /path/to/headless-tests --config /path/to/qa.local.json --accounts trader,observer --bonds 240210.IB --seconds 2 --interval-ms 650 --allow-qa-writes --report push-small.json

python3 verify_notification_push_latency.py --base-script /path/to/V42/tests/verify_notification_parallel.py --suite-dir /path/to/headless-tests --config /path/to/qa.local.json --accounts "$(python3 -c 'print(",".join("load"+str(i) for i in range(1,31)))')" --bonds <两个有真实资料的券码，逗号分隔> --seconds 10 --interval-ms 650 --p95-limit-ms 1000 --allow-qa-writes --report push-load.json
```

配置allowWrites=true，必须专用QA/隔离环境，留下报价历史，不能当生产无痕测试。环境提供独立看门狗及4GiB上限；本机看门狗20分钟/最低2GiB可用内存，测试进程另限180秒。接收缓冲8192消息/64MiB双限，溢出明确失败。

## 边界与清理

- 30用户2券900活跃提醒、固定改价节奏，非原20券9000提醒混合查询/已读场景；不直接比较速度提升。隔离库保留此前历史。Cal资料问题未修复，计算未验，未手填计算字段。
- 双用户2笔和负载60笔报价撤销，设置恢复；30专用账号删除；0有效测试报价/提醒，202160事件从1连续且发布水位到尾号。任务3服务及看门狗停止，共享依赖保留，无DM/IBOR写入。
- 原始报告及汇总见docs/test-results/notification-push-latency-20261210.json。源码编译检查/help通过；文档汇总首次读取中文JSON使用GBK失败，改显式UTF-8，原测试证据未变。
- 结论：报价响应快，但提醒真实到客户端仍积压十余秒，不能归因于查询轮询或drain。后续优化须以逐笔推送P95、全目标完整性为验收依据。
