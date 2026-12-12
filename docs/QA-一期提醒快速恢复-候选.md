# 一期 Notification 快速恢复 V1.10.45（QA候选）

## 分支与边界

- 独立分支：`codex/phase1-notification-fast-resume`；起点 `ca4e151c`。
- 已核对起点 QuoteSvr、NotificationSvr、Common 服务源码与一期 V1.10.44（`1e3fdd70`）一致。该提交含并行任务的文档/测试记录，但本次未引入其后续 OMS 重构或二期产品代码。
- 本次只升级 QuoteSvr、NotificationSvr及相应配置/SQL/增量测试。Common、BondSearch Core、客户端和计算器不修改。
- 用户要求保持独立，**本次产品代码不合入正在重构的主目录 main，不推远端产品分支，不部署生产**。
- 前序交付V1.10.44/163 UID1321041436；12月12日联网后已核对QA回邮1438、1440：Notification rel_1.0.0已合3073f909、Jenkins #23部署，协议级/PG回归通过，仍有明确容量和可用性风险。本次V1.10.45是一期独立候选，供QA合并审查和回归，不是生产验收版。

## 最终方案

1. Notification后台将报价输入、价格image、共享筛选分组及消费位置保存到**现有Notification业务数据库**。各节点使用同一DB/schema即可读取，不依赖上一个节点的本地磁盘。
2. 仅在来源输入、用户提醒计算和提醒落库均追平时发布检查点；忙时保留上次成功版本。输入按批维护不可变版本根，写库线程不遍历活动业务Map。
3. 报价从检查点的 `epoch/sequence` 补事件，固定已落库目标位置，逐页检查连续性。使用现有事件表与独立只读连接，不获取QuoteService全局业务锁。
4. 价格不补中间事件。QuoteSvr维护已生成FULL价格簿的每券版本目录，固定目录后分页比较，变化券直接取最新完整image；版本1或99都可直接取100。新恢复路径不调用计算器。
5. 完整目录扫描后才能移除本地多余券；空簿也是有效最终image。期间实时订阅继续缓冲，补齐后按原代次/位置规则衔接。
6. 复用旧提醒要求业务日期、Base资料、DM内容摘要及用户偏好相容。Core的进程内版本计数不能作为跨节点内容证明，因此后台额外计算资料摘要，并复用同一Core快照的摘要。
7. 无检查点、损坏、跨日、报价事件缺口、Quote价格流换代等情况执行新的分页全量恢复。报价状态和价格目录分别固定版本；报价状态先装载，随后补事件并接续实时流。失败不发布半份检查点，不静默忽略缺失事件。
8. 同一页最多请求3次，重试保留句柄、位置及requestId；超时/1009不会直接升级为全量。次数耗尽后本轮失败，由既有来源恢复退避重试；新的恢复轮次仍从最后持久检查点开始。会话过期/代次变化/缺口返回1007，才重新建立分页全量恢复。未把中途半成品作为持久检查点。
9. `events`按日界自动小批清理，前提是对应日终成功且完成序号已落库。清理只改变保留区间，不回退最高序号；正在补差的固定会话保护其需要的事件。新最高序号表、日界表和清理位置表由QuoteSvr创建，不改共享库。

## 内部接口

主题仍为 `ficc.quote.internal.state.query`、`ficc.price.internal.snapshot.query`（以源码 `QuoteSvrClient` 常量为准）；新增可选 `recovery` 模式，旧请求/响应及前端协议不变。仅既有可信后端网络使用，不能开放给终端用户。

| 主题/模式 | 请求关键字段 | 响应关键字段 |
|---|---|---|
| 报价 `stateOpen` | requestId、openId | handle、epoch、sequence、count |
| 报价 `statePage` | requestId、handle、offset | records[{kind,record}]、next、done；最多1000条且受字节上限约束 |
| 报价 `stateFragment` | requestId、handle、fragment、offset | base64分块、next、done、bytes、sha256 |
| 报价 `stateClose` | requestId、handle | closed |
| 报价 `events` | requestId、epoch、afterSequence、后续页固定target/eventHandle | epoch、events、eventHandle、target、nextSequence、done；最多1000条且受字节上限约束 |
| 报价 `eventFragment` | requestId、epoch、target、eventHandle、afterSequence、fragment、offset | base64分块、next、done、bytes、sha256 |
| 报价 `eventsClose` | requestId、eventHandle | closed |
| 价格 `open` | requestId、openId | handle、streamId、sequence、count |
| 价格 `catalog` | requestId、handle、offset | versions[{symbol,version}]、next、done |
| 价格 `images` | requestId、handle、symbols（最多256） | images[{symbol,version,image}]；按字节限额可能少于请求数 |
| 价格 `imagePage` | requestId、handle、offset | images、next、done；全量每页最多256券，不另取版本目录 |
| 价格 `fragment` | requestId、handle、symbol、offset | base64分块、next、done、bytes、sha256 |
| 价格 `close` | requestId、handle | closed |

最多2个固定目录会话；过期会话由既有后台心跳回收。价格分页只读固定image，实时更新不会污染已固定的目录。报价分页先在数据库限制回包字节数，再进入JVM。

报价状态和价格目录分别最多2个会话，事件补差最多8个会话。目录初始化不依赖有人调用旧全量接口；价格订阅初始响应现在只发`RESET_REQUIRED`，避免订阅时隐式生成巨量全量响应。旧Notification可识别该信号并显式恢复，但新旧混部仍需真实联调验证。

超过页预算的单条记录返回分块描述，收齐后校验SHA256再使用；硬上限64MiB/单条，超过时明确失败，不截断。初始open回复丢失后用相同openId重试仍得到同一个固定快照。事件分块复用本会话已编码缓存，避免每块重新读取整条大事件。

## 配置和数据库

源码 `config/service.properties` 与 Salt `files/config/service.properties` 同步修改，Jenkins沿用既有生成流程，不需手工补example。

| 服务/参数 | 默认值 | 含义 |
|---|---:|---|
| QuoteSvr `sync.recovery.pageMaxBytes` | 2097152 | 恢复单页预算，64KiB至16MiB |
| QuoteSvr `sync.recovery.sessionMillis` | 120000 | 固定价格目录期限，1至300秒 |
| QuoteSvr `events.retention.enabled` | true | 开启日终后自动事件清理 |
| QuoteSvr `events.retention.days` | 1 | 保留今天；可配1至30天，日终成功门禁独立生效 |
| QuoteSvr `events.retention.graceMinutes` | 60 | 当天零点起清理宽限，0至1440分钟 |
| QuoteSvr `events.retention.batchSize` | 1000 | 每5秒最多清理1000条，可配1至10000 |
| Notification `notification.recovery.enabled` | true | 检查点恢复开关 |
| Notification `notification.recovery.requestTimeoutMillis` | 5000 | 每次恢复请求超时，100至60000毫秒 |
| Notification `notification.recovery.pageAttempts` | 3 | 当前页最多尝试次数，1至5 |
| Notification `notification.recovery.retryDelayMillis` | 100 | 重试递增等待基数，0至2000毫秒 |
| Notification `notification.recovery.checkpointMillis` | 60000 | 两次成功检查点的最小间隔；1秒至1小时 |
| Notification `notification.recovery.maxBytes` | 1073741824 | 未压缩检查点容量上限；1MiB至4GiB，超限保留旧版本并报错 |

新增 `notification_source_checkpoint_head`、`notification_source_checkpoint_chunks` 两张表，位于现有 `db.schema`。启动自动创建；等价SQL为 `deployment/sql/006-source-checkpoint.sql`，随Maven复制至Salt部署资源。512KiB gzip块及检查点头同一事务提交；旧版本清理由同一事务执行。读取使用独立连接和一致数据库快照。未增加数据库账号或连接配置来源。

QuoteSvr新增`007-event-retention.sql`，随Maven资源和Salt打包。`quote_event_position`保存持久最高序号；触发器与事件写入同事务更新，清空events后重启也不归零。`quote_event_day_start`记录日期边界，`quote_event_retention`记录已清理位置及成功日终水位。清理状态使用独立行，避免长时间占用正常事件写入的最高序号行。首载无法判定日期的旧事件保守视作当日，新一天满足条件后才清理。启动账号需要建表/函数/触发器权限，初始化失败不冒充就绪。

后台清理有独立连接、SQL/锁等待上限，与恢复读只共享恢复专用锁；不占报价业务锁。数据库仍共享CPU、I/O和连接资源，不能承诺完全无资源竞争。DELETE后空间由数据库复用，物理文件不会立即缩小；沿用数据库autovacuum/运维管理，不自动VACUUM FULL。保留期是时间边界，不是固定磁盘字节上限；一天事件量和清理积压仍需监控。

先更新QuoteSvr，再更新Notification。回退Notification可设置 `notification.recovery.enabled=false` 并重启；这会退回旧全量恢复及其性能限制，不是新的分页路径。回退QuoteSvr旧二进制前，应先停止新增事件清理并评估旧代码依赖MAX(events.sequence)的序号风险；不能将已清理事件视为可还原。保留新表和触发器，禁止随意清空业务表。

## 增量自动化验证

新脚本 `tools/verify_notification_fast_resume.py` 使用Python3标准库，调用本包的定向JUnit测试。不发送整套测试集；既有测试夹具/依赖以V1.10.44为基线。

依赖：已有JDK8、Maven、现有Common/Core和PostgreSQL JDBC依赖；**独立测试PostgreSQL库**。测试创建随机schema并清理，不能连接生产库。密码只在本地环境提供，不能写入交付说明或结果。

```powershell
$env:FICC_TEST_PG_URL='jdbc:postgresql://127.0.0.1:55591/postgres'
$env:FICC_TEST_PG_USER='ficc_test'
python tools/verify_notification_fast_resume.py component --repo . --maven mvn.cmd --output test-results/fast-resume-run1
python -m unittest discover -s tools -p test_verify_notification_fast_resume.py
```

需要密码时设置既有 `FICC_TEST_PG_PASSWORD`；不需要时为空。`--offline`仅用于依赖已齐备的环境。结果目录必须新建，每组件240秒进程树看门狗，存在失败或跳过不计通过。

生产日志只读检查：

```bash
python3 tools/verify_notification_fast_resume.py logs --path NotificationSvr.log --max-ms 5000
```

`SOURCE_CHECKPOINT state=SAVED`表示检查点已提交；`SNAPSHOT_LOADED mode=CHECKPOINT`仅表示恢复输入装载；**`SOURCE_SYNC state=READY mode=CHECKPOINT elapsedMillis=...`**才表示本轮输入、用户计算及落库追平。该耗时从来源恢复开始计，不包含JVM、DM/Base初始化。日志检查通过不等于业务一致性或30万至50万报价验收通过。

## QA真实链路待验

本机现已完成真实GW、真实DM/Base资料（132931条）、2账号/1券/2笔有效报价的验证：检查点重启保留提醒ID和已读；停机期间两次改量，实际补2事件/取1只券最新image，触发快照报量精确为4；删除隔离测试库检查点后走PAGED_COLD并恢复非空提醒。清理完成，偏好恢复，报价撤销，历史保留。过程的脚本文件重名失败和一次用户首载1009均保留并修正重跑，最终严格用例通过，见`docs/test-results/notification-fast-resume-live-20261212.json`。

| 本机小样本 | 来源恢复至READY | 进程启动至READY |
|---|---:|---:|
| 检查点重启，无新增报价事件 | 2647ms | 14040ms |
| 停机期间两次改量 | 2664ms | 14422ms |
| 无检查点分页冷恢复 | 76ms | 11616ms |

以上不是性能压测；检查点路径还包含资料一致性摘要核对，因此小样本不一定比冷恢复更快。未测客户端UI、跨机器恢复和10万券/30万至50万报价。QA仍需执行以下现场场景：

- 使用真实DM券/真实GW和两个专用测试账号建立少量已确认双边报价，保存提醒ID、已读状态与报量；等待检查点SAVED。
- 只停止Notification，在另一节点连接同一业务DB启动；核对恢复模式、两个用户的提醒ID/已读状态/数量及最新报量，和冷恢复结果一致。
- 停机期间改量/撤销/创建报价、更新同券价格多次；验证只补报价缺口、价格直接更新到最终image，无丢失或重复提醒。
- 覆盖偏好/资料更新、跨日、QuoteSvr同时重启、无/坏检查点、缺失事件、实时消息穿插及数据库变慢/失败。验证失败回退和旧检查点保留。
- 前端未改；仍需用同事活动客户端验证页面与推送。增量组件测试不能替代这些真实链路检查。

## 性能与尚未验证的边界

目标是10万券、30万至50万报价的同步尽量不超过5秒，**本次尚无该规模实测，不承诺达标**。另行记录进程启动总耗时、检查点加载耗时和追平耗时，不能混用。

共享检查点仍需O(工作集)读取/解压/建立索引；首次冷启动、跨日或Quote价格流换代走新的分页全量路径，仍需传输/装载完整工作集。连续繁忙可能延迟产生新检查点，造成重启补拉区间变大。资料变化、偏好变化需要重新计算；较老检查点的较大脏范围仍可能触发既有全量计算门槛。会话必须在TTL内完成；次数耗尽重开一轮不保证继续保留原页进度。

1GiB默认未压缩检查点容量、64MiB单条记录上限需要根据真实数据确认。2MiB现在是页预算，大记录可分块；容量硬超限明确失败，不能通过静默截断来恢复。新增恢复查询与编码不占QuoteService业务锁；QuoteSvr原有存储重连/启动重建和旧显式全量接口仍有全局锁，未声称整服务锁竞争全部修复。需经QA真实链路和授权规模测试后，才能作为生产验收版。

## QA既有风险与本包边界

已收QA1438/1440。本包没有改变V44的用户分片架构；QA指出的共享落库/查询队列与全局failure、`notification_user_events`无保留期、每用户常驻线程无上限/回收，以及停机/失败自愈/DB重连问题仍需单独整改。**本包清理的是QuoteSvr的`events`，不是Notification的`notification_user_events`**，不能据此关闭QA的事件增长问题。首次启动8秒查询超时也未在本包修改Common或延长其超时。

本包与主目录正在进行的Quote重构、二期设计完全分开；不要将两条分支相互整目录覆盖。先在一期分支评审本包相对ca4e151c/V44的逐组件补丁，保留QA较新代码；如生产基线不是该一期版本，先反馈差异，不直接覆盖上线。两组件完整源码用于核对，包并非全服务累计发布。
