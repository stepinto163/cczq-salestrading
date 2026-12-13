# V1.10.49 一期提醒时间列及冷恢复超时修复

本包适用生产版加V1.10.45启动同步优化。来源为“FICC开发-只读分析”会话的 `codex/phase1-notification-fast-resume` / d2325354，产品恢复代码c4936c1f；V46/V47只增加测试工具。上一封已发送版本V48为二期，**本包不是要求一期先升级V48**。发布编号全局递增，适用基线单独说明。

QA现场基线：Notification rel_1.0.0 727b4f7e、Quote 5125ad53及QA TBase兼容8456d70/e5c95f8（#267 / UID1321041447）。本次只交付Common和Notification增量，不覆盖Quote，也不回退上述兼容修复。未包括二期OMS/PMS/VMS拆锁、GW异步reply、二期日志改造。完整组件源码供对照，**合并优先应用组件patch并先git apply --check，保留QA较新实现，禁止整目录覆盖**。

## 修改

- 启动自动增加可空 `notifications.create_time timestamptz`，无默认值，不在DDL阶段批量改写历史。DDL锁等待2秒，失败明确启动失败，不能冒充已迁移。
- 时间仍取原JSON `createTime`，不改变其含义或前端字段。写侧同时维护正式列；数据库触发器兼容旧版只写payload的插入/更新，支持程序回退，不要求删除新列。
- 独立后台连接自动建立三项并发索引、每批256条回填，批间让出100ms。失败记录堆栈，30秒重试，已提交批次保留；重启从仍为空的行继续。缺时间记录保持空值，不伪造时间。
- 三个互斥分支分别读取active、正式时间列符合日期的inactive、未回填且原JSON时间符合的inactive，各取128条，再按原id顺序合并取128条。回填中和回填后均保持原工作集；历史不删，已读不清，协议不变。
- 普通SQL默认8秒不变；Notification启动/存储恢复的工作集查询每页独立30秒，事务局部设置，结束或失败后恢复原普通预算。socket为45秒。连接建立默认5秒与SQL预算分开。其他服务不主动启用更长恢复预算。
- 后台索引/回填使用独立120秒维护预算、2秒锁等待和125秒socket；并发建索引失败遗留的无效索引会在重试时重建，不阻塞业务线程等待任务。

## 自动配置与观察

源码 `config/service.properties` 和Salt同名模板同时维护，Jenkins直接生成，不需要手工复制example或跑全量UPDATE：

```properties
db.statementTimeoutSeconds=8
db.recoveryStatementTimeoutSeconds=30
db.socketTimeoutSeconds=45
notification.storage.backfillBatchSize=256
notification.storage.maintenanceTimeoutSeconds=120
```

- `WORKING_SET_SCHEMA state=INITIALIZED`：字段与兼容触发器已建立，不代表回填结束。
- `NOTIFICATION_WORKING_SET state=LOADING/LOADED`：本次实际恢复页数、条数、逐页和累计耗时。
- `NOTIFICATION_STORAGE state=INDEX_READY/BACKFILL/RETRY`：索引、迁移进度及失败。
- `component=WORKING_SET_MIGRATION state=INITIALIZED`：本次回填、索引及统计更新完成。
- `SOURCE_SYNC ... state=READY` 仍按原规则表示提醒来源同步完成，与迁移完成是不同状态。

首次升级旧数据尚未回填时仍走兼容读取，优化效果未完全体现；这里使用30秒兜底，不宣称任意规模都能按时恢复。后台并发索引操作需在QA实际TBase版本验证；本机真实PG通过不能替代TBase兼容验收。失败时保留正确的兼容查询并明确告警，不静默宣称迁移完成。

## 增量Python验收

沿用既有纯Python无界面套件配置和依赖，新增脚本 `tools/verify_notification_time_column.py`；每个用例代码均写目的、输入、预期。依赖Python3、psycopg2-binary及既有 `cgws_ficc_tests/transport.py` / `gateway_wire.py`，无C#。DB验证只读；选择第七项真实网关验证才需要客户端账号。

```bash
python3 tools/verify_notification_time_column.py --config /path/to/qa.private.json --schema ficc_salestrading2 --account trader --suite-dir iteration1/headless-tests --report time-column-report.json
```

`trader`是既有配置accounts下的别名，schema以现场实际值为准。省略 `--account` 只跑六项数据库检查。默认等待回填120秒，可用 `--wait-seconds` 延长；超时只报告未完成，不修改服务。配置保持既有 `databases.ficc.dsn`、`gateway`、`accounts` 结构；本包不提供现场凭据。

七项：时间列类型、回填完成、JSON/列一致、旧写入兼容触发器启用、有效索引、新旧工作集与分页ID完全一致、真实登录/提醒接口。只读脚本不会代替真实写入/重启测试；源码增量 `NotificationWorkingSetStorageTest` 覆盖270条旧记录分批续填、缺日期、旧版写入及恢复失败后预算恢复。

QA请使用原有约159795条真实分布验证首次升级、回填后冷/热启动及断线恢复，保留EXPLAIN(ANALYZE,BUFFERS)、工作集行数/全表行数、页耗时、总就绪时间和内存。测试前后核对历史总数及已读；正常业务继续写入时应按固定时点/停写窗口核对，不能把自然增长误判成迁移变化。不要只用空表通过代替原报错场景。

## 实际验证及边界

- Common 193项：192通过、1跳过；Notification 135项：133通过、2可选负载跳过，零失败。包括真实PG隔离schema增量。
- 真实GW、真实Base/DM、一期Quote和两个账号：6项通过。报价生成提醒及已读、旧表重启自动加列/回填、检查点保留ID/已读、停机改量补差、无检查点分页冷恢复。测试报价撤销，偏好恢复。
- 同一增量Python脚本7项通过。重启进程到READY分别约11.96秒、12.78秒、9.96秒；小样本来源同步约2.34秒、2.28秒、0.167秒。不是16万条冷库性能成绩。
- 首轮测试堆过小造成Base/Notification加载失败，随后完整回归末轮触发4GB空闲保护；用户释放内存后按既有配置完整重跑成功。中断残留已处理，隔离服务已停，历史留在隔离schema。均记录在证据中。
- QA TBase、原16万条冷库超时复现及优化幅度、客户端UI未在本机完成。本包为待QA现场验收候选，不作为生产性能已验收版本。未自动部署生产。

证据：`docs/test-results/notification-time-column-20261213.json`。QA原有其余P0待办不因本包自动关闭。
