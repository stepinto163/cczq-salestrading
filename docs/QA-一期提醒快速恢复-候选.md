# 一期 Notification 快速恢复候选

## 分支与边界

- 独立分支：`codex/phase1-notification-fast-resume`；起点 `ca4e151c`。
- 已核对起点 QuoteSvr、NotificationSvr、Common 服务源码与一期 V1.10.44（`1e3fdd70`）一致。该提交含并行任务的文档/测试记录，但本次未引入其后续 OMS 重构或二期产品代码。
- 本次只升级 QuoteSvr、NotificationSvr及相应配置/SQL/增量测试。Common、BondSearch Core、客户端和计算器不修改。
- 用户要求保持独立，**本次产品代码不合入正在重构的主目录 main，不推远端产品分支，不部署生产**。
- 本文是候选说明，不是已编号的正式发布。当前可核实前序交付为 V1.10.44；163读取受阻，尚未核对新回邮，不猜测后续版本号。

## 最终方案

1. Notification后台将报价输入、价格image、共享筛选分组及消费位置保存到**现有Notification业务数据库**。各节点使用同一DB/schema即可读取，不依赖上一个节点的本地磁盘。
2. 仅在来源输入、用户提醒计算和提醒落库均追平时发布检查点；忙时保留上次成功版本。输入按批维护不可变版本根，写库线程不遍历活动业务Map。
3. 报价从检查点的 `epoch/sequence` 补事件，固定已落库目标位置，逐页检查连续性。使用现有事件表与独立只读连接，不获取QuoteService全局业务锁。
4. 价格不补中间事件。QuoteSvr维护已生成FULL价格簿的每券版本目录，固定目录后分页比较，变化券直接取最新完整image；版本1或99都可直接取100。新恢复路径不调用计算器。
5. 完整目录扫描后才能移除本地多余券；空簿也是有效最终image。期间实时订阅继续缓冲，补齐后按原代次/位置规则衔接。
6. 复用旧提醒要求业务日期、Base资料、DM内容摘要及用户偏好相容。Core的进程内版本计数不能作为跨节点内容证明，因此后台额外计算资料摘要，并复用同一Core快照的摘要。
7. 无检查点、损坏、跨日、报价事件缺口、Quote价格流换代等情况保留原全量恢复。失败不发布半份检查点，不静默忽略缺失事件。

## 内部接口

主题仍为 `ficc.quote.internal.state.query`、`ficc.price.internal.snapshot.query`（以源码 `QuoteSvrClient` 常量为准）；新增可选 `recovery` 模式，旧请求/响应及前端协议不变。仅既有可信后端网络使用，不能开放给终端用户。

| 主题/模式 | 请求关键字段 | 响应关键字段 |
|---|---|---|
| 报价 `events` | requestId、epoch、afterSequence、后续页固定target | epoch、events、target、nextSequence、done |
| 价格 `open` | requestId | handle、streamId、sequence、count |
| 价格 `catalog` | requestId、handle、offset | versions[{symbol,version}]、next、done |
| 价格 `images` | requestId、handle、symbols（最多256） | images[{symbol,version,image}]；按字节限额可能少于请求数 |
| 价格 `close` | requestId、handle | closed |

最多2个固定目录会话；过期会话由既有后台心跳回收。价格分页只读固定image，实时更新不会污染已固定的目录。报价分页先在数据库限制回包字节数，再进入JVM。

## 配置和数据库

源码 `config/service.properties` 与 Salt `files/config/service.properties` 同步修改，Jenkins沿用既有生成流程，不需手工补example。

| 服务/参数 | 默认值 | 含义 |
|---|---:|---|
| QuoteSvr `sync.recovery.pageMaxBytes` | 2097152 | 恢复单页预算，64KiB至16MiB |
| QuoteSvr `sync.recovery.sessionMillis` | 120000 | 固定价格目录期限，1至300秒 |
| Notification `notification.recovery.enabled` | true | 检查点恢复开关 |
| Notification `notification.recovery.checkpointMillis` | 60000 | 两次成功检查点的最小间隔；1秒至1小时 |
| Notification `notification.recovery.maxBytes` | 1073741824 | 未压缩检查点容量上限；1MiB至4GiB，超限保留旧版本并报错 |

新增 `notification_source_checkpoint_head`、`notification_source_checkpoint_chunks` 两张表，位于现有 `db.schema`。启动自动创建；等价SQL为 `deployment/sql/006-source-checkpoint.sql`，随Maven复制至Salt部署资源。512KiB gzip块及检查点头同一事务提交；旧版本清理由同一事务执行。读取使用独立连接和一致数据库快照。未增加数据库账号或连接配置来源。

先更新QuoteSvr，再更新Notification。回退Notification可设置 `notification.recovery.enabled=false` 并重启；保留新表无影响。不要删除既有报价事件、提醒或偏好数据。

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

- 使用真实DM券/真实GW和两个专用测试账号建立少量已确认双边报价，保存提醒ID、已读状态与报量；等待检查点SAVED。
- 只停止Notification，在另一节点连接同一业务DB启动；核对恢复模式、两个用户的提醒ID/已读状态/数量及最新报量，和冷恢复结果一致。
- 停机期间改量/撤销/创建报价、更新同券价格多次；验证只补报价缺口、价格直接更新到最终image，无丢失或重复提醒。
- 覆盖偏好/资料更新、跨日、QuoteSvr同时重启、无/坏检查点、缺失事件、实时消息穿插及数据库变慢/失败。验证失败回退和旧检查点保留。
- 前端未改；仍需用同事活动客户端验证页面与推送。增量组件测试不能替代这些真实链路检查。

## 性能与尚未验证的边界

目标是10万券、30万至50万报价的同步尽量不超过5秒，**本次尚无该规模实测，不承诺达标**。另行记录进程启动总耗时、检查点加载耗时和追平耗时，不能混用。

共享检查点仍需O(工作集)读取/解压/建立索引；首次冷启动、跨日或Quote价格流换代仍走原全量路径。连续繁忙可能延迟产生新检查点，造成重启补拉区间变大。资料变化、偏好变化需要重新计算；较老检查点的较大脏范围仍可能触发既有全量计算门槛。

1GiB默认未压缩容量及2MiB单事件/单券image页上限需要根据真实数据确认；超限明确失败并回退，不能截断。未优化原全量同步的全局锁，也未保证其在大规模场景稳定。需经QA真实链路和授权规模测试后，才能作为生产验收版。
