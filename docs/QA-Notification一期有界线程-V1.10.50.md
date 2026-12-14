# NotificationSvr 一期有界线程与数据库断连恢复 V1.10.50

日期：2026-12-14。适用 QA `rel_1.0.0 / 52fcba6895223946f16ce5983635811772d4d395`。前序交付 V1.10.49；此次仅 NotificationSvr 增量，不含二期 Quote 重构、Common、客户端或数据库结构变更。

## 来源与合并

独立分支 `codex/notification-phase1-bounded-workers`，目录 `C:/Users/loong/.codex/worktrees/notification-phase1-bounded-workers/ficc`。从已发一期 V1.10.49 本地分支 `2909d68f` 建立，产品基线 `7c6e86e3`。QA 最新邮件 UID1321041453 确认仍在上述 rel_1.0.0 提交。QA 完整 Git 对象没有回传，本包提供相对上次一期交付的增量补丁及变更文件，不用本地旧组件整目录覆盖 QA。

在 NotificationSvr 仓库 rel_1.0.0 上先建立工作分支，核对 HEAD 后执行 `git apply --check patches/NotificationSvr.patch`，再应用、构建、回归。若检查失败，保留 QA 差异并回传冲突，不强制覆盖。主目录 main 只接收相同最小增量用于本地集成，交付始终从独立一期分支导出，不据此将二期合入生产分支。

## 修改

- 原来每用户两个永久线程，改为固定计算池和输出池。用户状态、命令顺序、事件序号独立；同一用户同类任务最多一个在途。满队列保留状态，轮转重试；禁止 CallerRuns。持续有进展的任务进入队尾继续，避免每批恢复额外等待 5ms。
- 数据库检查由独立落库线程执行，来源线程只发信号。空闲时也检查连接，补发查询前恢复连接，不再依赖下一笔业务写入触发重连。短暂断连不清空内存、不主动更换用户事件 epoch；原批次和顺序保留。
- 保留异步持久化既有语义：内存可见/应答可能早于数据库提交；进程崩溃与数据库短断连不同。此包未改变业务确认边界、未增加旧执行器切换开关。
- 原测试整段 JSON 搜索价格字符串，改为定位目标报价的价格字段，且必须命中目标；不能以重跑通过简单认定历史失败没有问题。
- 真实事务新增两种故障：提交前连接关闭、提交成功但成功结果丢失。核对原批重试、事件唯一且顺序连续、最后版本不回退。

## 自动部署配置

源码 `config/service.properties` 与 Salt `salt-formula/cgws-ficc-saletrading-notificationsvr/files/config/service.properties` 同步，Jenkins 沿用现有生成流程，不要求现场手工补文件。

```properties
notification.compute.threads=8
notification.output.threads=8
notification.commit.capacity=64
notification.commit.asyncPersist=true
```

计算线程范围 1–32，输出线程 2–32；两个池分别受固定线程数及待执行槽数约束。commit.capacity 保留旧键名，现为两个池各自的待执行槽数，不是用户数量。每用户命令队列、输出槽及全局输出/落库字节预算仍保留。另有两个调度线程和一个落库线程；不包括服务既有网络、来源、目录刷新等线程。

`asyncPersist=false` 明确启动失败，不是回滚开关。回退采用已保存的 V1.10.49 组件版本，按现有流程停止新实例后部署旧实例，不能双实例同时写同一库；此次无新增表或数据格式迁移。QA 仍需验证实际回滚操作。

## 实际验证

- 本轮一期 Common 依赖构建：193 项，192 通过、1 项跳过；Common 无源码改动，不随包覆盖。
- Notification 全部组件：140 项，138 通过、0 失败、2 个可选规模测试跳过。覆盖真实 PG 连接终止、提交前/提交后故障、队列满拒绝及状态回滚、用户隔离、流水补发。
- 真实 GW 双账号功能 9 项通过：真实 CalSvr 算价、非空提醒、已读和推送、备注保持状态、改量重新提醒、撤销、空闲断库恢复、恢复后双用户更新。数据库连接恢复观测 681ms；不等于重启耗时或故障恢复 SLA。
- 真实进程恢复 5 项通过：登录/非空已读、检查点重启、停机两次修改补差、无检查点分页全量。未运行图形客户端。
- 真实线程核对：8 个计算、8 个输出、2 个调度、1 个落库，旧 notification-user-* 线程为 0。用户数增长时的高负载性能仍待测。
- 最低空闲内存 8.329GiB；4GiB 外部保护线保留。测试报价全部撤销、偏好恢复，当前有效/待确认测试报价为 0；专用历史保留，三个隔离服务已停止，共享服务未停。

失败记录未省略：首次 Common 安装与 Notification 构建重叠造成依赖类缺失，顺序构建后通过；新测试曾在重连前即要求成功收到1009，修正为验证连接 PID 改变再补发；新事务测试误将 SELECT 放入写入批次，改合法 UPDATE；第一次真实链路 CalSvr 首次请求超时，清理后在真实计算恢复时重测通过。没有用预填算价/提醒字段绕过链路。

证据：[脱敏验证结果](test-results/notification-phase1-workers-20261214.json)。QA/生产部署与验收未执行。

## 增量 Python

只新增 `tools/verify_notification_phase1_workers.py`。复用 V1.10.41 已交付的 `verify_notification_bounded.py` 及 V1.10.25 起的纯 Python headless 传输基线；不默认发送整套测试集。已核对 V41 原包 helper 与本机本轮使用版本字节相同，SHA256 `f36d6215fd1453cc2b08a3a9a526dce1a969d662c83581f9f570e5a5e6428803`；若 QA 不一致先核对，不混用。Python 3.10+；普通功能用已有网关依赖，显式断连测试另需既有 `psycopg2-binary`。本机版本 2.9.13。

```bash
python3 tools/verify_notification_phase1_workers.py --config /path/qa.private.json --suite-dir /path/headless-tests --helper-dir /path/existing-tools --accounts trader,observer --bond 240210.IB --report result.json --allow-qa-writes
```

沿用原测试配置：`gateway`、`accounts.trader/observer` 和 `allowWrites=true`。需真实基础资料与 CalSvr；两账号必须不同，不自动扩大负载。会创建报价、改偏好并清理，历史保留，不用于生产只读检查。

独立测试 schema 的数据库故障验证再加：

```bash
--allow-db-disconnect --notification-schema ficc_test_notification_workers
```

配置还需原 `databases.ficc.dsn`。脚本仅通过该 schema 的 advisory writer lock 唯一定位并终止 Notification 存储连接，不关闭数据库；账号需要终止自己测试连接的权限。只接受明确测试 schema 前缀，禁止为了测试而指向生产。需独立外部看门狗及原内存保护；重启测试继续使用既有 V1.10.47 工具，按其进程归属核验要求运行。

## 尚未关闭

- legacy 空分支/索引热点：QA UID1452 已报告普通 VACUUM 未改善。本包不删除兼容查询、不建未经验证的索引，需单独按 TBase 实际计划设计。
- 数据库主备切换、另一实例接管后原实例恢复，不等同于本次同库短暂断连，未验收。
- 十万券、多人持续流量、所有输出线程同时慢网络、完整启动五秒目标、QA TBase/客户端页面、实际版本回滚未验证。
- 原有同步日志异常分支、共享回执短锁及单来源输入仍是后续核查项；本包不能被描述为彻底清除所有热路径 I/O 或全局锁。
- 内部 event.query 与客户端 report 是不同协议，本包未强制前端改按用户内部流水去重；内部真实 GW 授权账号补发仍需 QA 单独覆盖。
