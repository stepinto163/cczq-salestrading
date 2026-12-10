# NotificationSvr V1.10.42 候选交付

前序V1.10.41已发UID1321041422；QA原始来源仍为rel_1.0.0/56fd7ae（UID1321041420）。本次完整Notification组件源码及相对V1.10.41补丁，不含前端、Common、Core、Quote改动。QA若未合V41，可使用完整组件逐项合并；有较新改动时保留同事代码，不能盲盖。源码提交与哈希以manifest为准。

## 改了什么

1. 默认4个计算线程：不同用户可并行，同用户顺序推进。每次最多128条，先预留有界内存，队列满则暂停；不退回调用线程做I/O。
2. 计算、持久化、发送线程直接交接内存对象，正常新通知不再先序列化入库再读回执行。持久化和发送各自独立线程；已就绪小批可合并事务，仍有128条和字节预算，不等待凑批。
3. 用户已确认“分批提交、逐步可见”：每批提交后才更新页面与推送，整轮不再同时生效；中途总数可能短暂变化，最终配对必须与原规则一致。原逐对提醒、ID、已读、前端协议不变，前端无需修改。
4. 提交结果不确定时凭事务内批次标记核查，输出失败保留原epoch/sequence重试。正常路径不从事件表读回新事件；重启/恢复仍用原事件表。新表`notification_commit_batches`自动创建，发送水位保存后删除，重启清理旧凭据，不删除通知/事件。
5. 按本轮已知的变更ID和用户更新内存快照、匹配索引与视图；无关用户不重新筛选。首次打开、全量恢复及参考资料/分组变化仍有全量检查。
6. 完成事件直接唤醒协调器，避免每次线程交接等待定时轮询；唤醒合并、取消任务及时移除，仍只有一个来源状态所有者。
7. POM把部署SQL副本刷新提前到generate-test-resources，避免增量构建在测试时读到上次打包的旧副本；不改同事POM版本/依赖。调度器测试等待任务完成并释放配额，消除任务体标记先于完成的断言竞态。

## 配置与部署

两份service.properties保持一致，由现有Jenkins/Salt生成。新增：

```properties
notification.compute.threads=4
notification.commit.capacity=32
notification.commit.maxBytes=67108864
```

`commit.maxBytes`是保守对象估算的流水预算，不是整个JVM的硬上限；配额覆盖生成/排队/提交待应用/输出待完成。单条超过普通批次额度可独占更大配额，超过流水总预算则保留任务并告警，需调整预算后恢复。沿用`DBPoolConfig.ini`、既有schema/连接生成方式及QA POM 0.1.1，不手工改源库。数据库用户需有既有建表权限；也可先执行包内deployment/sql建表脚本。

日志：`SOURCE_SYNC ... state=READY`说明来源追平；`NOTIFICATION_COMMIT_QUEUE state=RETRY stage=PERSISTENCE/OUTPUT action=RETAIN_HEAD`表示保留队首重试，含队列/字节数，30秒重复告警；`RECOVERED`说明相应I/O恢复。数据库/输出失败期间查询仍看最后提交快照，写入口暂不可用，不清空已接收批次。沿用用户批准的来源缓冲溢出恢复能力，不能保证恢复每个中间变化。

## 实际验证与限制

- 实际POM+隔离PostgreSQL：87项，85通过，2项可选规模跳过。覆盖用户顺序/隔离、队列满、慢输出、提交实际成功后异常、分组事务重试序号、单行扩额、重启标记清理、增量索引和调度唤醒。组件故障测试不是生产故障演练。
- 真实GW、Quote、FiccBase、Cal、Notification：报价到双方提醒、已读推送及隔离、备注不重弹、改量新提醒、同用户连续修改、Refer移除；最终运行和重启结果见附带JSON。
- 30个独立账号、20券、9000条提醒、30秒混合操作：查询P95 284ms、已读312ms、报价修改250ms；全分页唯一性、最终报量及测试清理通过。最后报量追平仍17.45秒，V41为18.18秒；不能宣称已达到每秒1000条或实时新鲜度全面达标。
- Notification堆上限4GiB，真实132931条基础资料，约2GiB基础预算；计算线程4，JVM ActiveProcessorCount=2。121次采样峰值已用3453.56MiB、末次老年代1435.33MiB，Young GC增49、Full GC增0。实际POM打包成功，63个运行class与jar逐字节一致。短测不代表全天稳定。
- 最终打包代码9项真实功能及重启通过；重启12.77秒READY，ID/已读保留。隔离库140585事件从1连续至尾号，发布追平；0有效测试报价、0有效提醒，30专用账号已删除，本任务服务/看门狗已停止。
- 首轮因本机旧Cal资料为空失败；恢复其真实上游后通过。一次额外旧Base占用内存导致看门狗停止服务，未算通过；60条报价和30项偏好依日志补清理后重跑。失败记录保留。
- 来源仍按轮推进；旧已读/设置命令仍串行经过持久化线程，框架RPC等待未改。触发键已读历史检查仍在后台查库，未宣称所有数据库读取都消失。参考资料刷新按既有机制触发下一轮重算，不承诺整轮多字段原子版本。
- 未测客户端页面、生产全天、跨机HA、24万报价规模；持续吞吐和最终新鲜度未验收。仅作QA合并审查与回归候选，不据此直接生产发布。

## 增量Python

附件`tests/verify_notification_parallel.py`，每个用例注明目的、输入、预期。依赖已发V1.10.25及V1.10.27/V1.10.28修正套件中的`cgws_ficc_tests.transport`、既有Python3依赖及JSON账号/网关配置，无新增C#或共享依赖。用现有可登录账号，专用QA测试配置`allowWrites=true`；不得在生产当无痕工具使用，会留下报价历史。

```bash
python3 tests/verify_notification_parallel.py --suite-dir /path/to/headless-tests --config /path/to/qa.local.json --mode functional --accounts trader,observer --bonds 240210.IB --require-calculation --allow-qa-writes --report functional.json
python3 tests/verify_notification_parallel.py --suite-dir /path/to/headless-tests --config /path/to/qa.local.json --mode load --accounts load1,load2,load3,load4,load5,load6,load7,load8,load9,load10,load11,load12,load13,load14,load15,load16,load17,load18,load19,load20,load21,load22,load23,load24,load25,load26,load27,load28,load29,load30 --bonds <20个有真实基础资料的券码，以逗号分隔> --seconds 30 --seed-interval-ms 20 --allow-qa-writes --report load.json
```

先功能再负载，单实例、独立超时/内存看门狗、4GiB堆上限。30个账号为独立用户，所选券测试前不得有其他测试活跃报价干扰数量。脚本通过真实create/update/refer建数并清理，不手工填估值。异常保留`*.cleanup.json`，须按日志核查不确定写入并恢复偏好。`performancePassed`只表示接口P95达标，必须另看`finalQuantityConvergenceMs`，不能把它当吞吐/新鲜度验收。
