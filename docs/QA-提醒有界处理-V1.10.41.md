# NotificationSvr V1.10.41 候选交付

前序统一交付V1.10.40；本次Notification组件以QA回传rel_1.0.0/56fd7ae为基线。已核对163 UID1321041420完整源码的91项manifest，与1417重叠源码一致；原版独立导入efd4b48b后修改。保留QA的0.1.1依赖、DBPoolConfig.ini、sales_trading源码默认及QA/生产部署模板，不回退同事打包修复。

## 改动及兼容性

1. 对价仍逐对生成，三笔对四十笔仍是每人120条。原notificationId、alertKey、已读、弹窗、报价快照及前后端协议保留，前端不用修改。
2. 生成128条或约1MiB候选即处理并释放；整轮仍为一个事务，提交前不推送。跨批次时连接临时表只暂存变更编号，提交后分页应用内存；不足一批直接保留这一有界批到提交后，省去临时表中转。避免整轮持有desired/changes/events胖对象。单条超大事件完整处理并告警，不截断业务。
3. 相同内容报价快照只读复用，复用目录各最多4096项；换算缓存最多256项。已提交目录共享只读嵌套对象，出参边界复制。失效提醒完整内容仍在数据库，内存只保留身份、创建时间、已读及索引元数据，不再持有胖报价。
4. 停滞监测只告警，不因30秒慢阶段作废来源或启动第二写者。真实断连、缺口、缓冲溢出仍恢复。来源缓冲8192条且64MiB序列化字节上限，后台单轮128事件/25ms预算；这只是吸收突发，不是无限容量或持续吞吐保证。
5. 已提交事件从原事件表分块发布；成功交给传输层后保存发布水位，失败按原epoch/sequence重试，重启续发。首次升级从现有尾号接续，避免重弹全部旧历史。发送成功但保存水位失败时可能重复原序列，不声称端到端exactly-once。
6. 客户端命令每轮最多8条/60ms，然后必定让来源处理推进；已读只刷新所属用户视图。稳定目录按活跃提醒索引构建，不重复扫描当日所有失效记录。没有通过放宽1秒P95目标来报告通过。

## 范围与合并

- 完整Notification组件源码、基于原版的补丁、增量Python、测试证据及本说明；不包含客户端、Common/Core或其他服务修改。
- 没有新增持久业务表。自动使用原notification_metadata中的notificationPublishedSequence；连接临时表notification_recompute_stage不供外部业务查询。现有服务账户须有TEMP权限；沿用原建表权限。
- 使用QA现有Jenkins流程生成部署配置。源码和Salt的notification.source.queueCapacity均为8192，queueMaxBytes仍67108864；source.requestTimeoutMillis保持60000。不要只替换Java而漏掉配置。
- JVM最大堆按用户要求4GB，按约2GB基础数据预算评估剩余空间；这不是JVM隔离分区。需要以真实资料和实际提醒数量复测，不能把组件512MB测试解释成完整服务只需512MB。
- 全部授权的本轮Notification改动随包。其他此前未验项目（Quote性能回传d996a9b、生产只读工具回传、24万报价同步规模、提醒summary需求）保持独立台账，没有夹带未经审查合并。

## 实际验证

最终数字见随包test-results/notification-bounded-final-20261210.json；该文件区分组件、真实网关、性能和失败尝试，不把组件断言当UI验收。

- 实际交付POM连接隔离PostgreSQL：70测试，68通过、2个可选规模测试跳过。覆盖整轮回滚、提交后内存应用失败恢复、发送失败后原序列续发、字节分块、已读/撤销、无关备注不再提醒、目录共享、失效快照释放和小批快路径回滚。随后实际POM打包成功；打包阶段无PG环境时自动跳过41项，不拿该阶段替代前述PG回归。
- 最终源码单用户9800提醒/512MB组件短测另行通过：生成提交2411ms、打开200行122.876ms、无变化重算206ms；候选峰值128条/296776序列化字节。它使用本机整合依赖构建；实际交付POM的生产class与实连测试class逐字节一致，POM仍保留QA的0.1.1版本。
- 真实网关使用实际FiccBaseSvr的132931条资料、QuoteSvr及CalSvr；普通债券补算和提醒功能闭环已测。含权2228017被本机旧Cal适配器明确拒绝，不能称含权估值链路通过。Ubuntu旧Base给Cal加载后停止，Cal使用已加载资料；FiccBase仍真实运行。
- 30用户、20券、9000提醒、30秒混合：7119次总请求，正式负载2343轮；查询P95 234.07ms，已读651.41ms，报价修改169.81ms。全分页/最后报量核对/600报价清理/30设置恢复通过；**负载结束后最后报量全部收敛仍耗18.18秒，持续吞吐和实时新鲜度尚未验收**，不能据接口P95直接上线。前期1024队列的突发/清理溢出，以及已读P95约1.01秒失败均保留。
- 4GB完整服务117次采样：堆已用峰值约3764MiB，末次老年代约1484MiB；Young GC增63、Full GC增0，无强制GC。该轮未出现来源队列溢出、停滞重试或OOM；短测不证明全天稳定。真实进程重启17.74秒恢复READY，配对ID与已读状态保留。隔离库300678条事件序号连续，发布水位追平，最终有效测试报价/活跃提醒均0；30个专用账号已删除。
- 本机没有修改DM/IBOR数据；使用隔离业务schema和专用测试账号。测试报价通过真实Refer清理，历史仍存在；它不是生产无痕测试。

## 增量Python使用

沿用已发V1.10.25及V1.10.27/V1.10.28修正的纯Python cgws_ficc_tests/transport.py、Python依赖和现有账号配置。此次脚本不依赖C#，不重复发送整套套件。每个用例代码内标明目的、输入、预期。

配置需gateway、accounts及allowWrites=true；不要将密码放命令行或回邮。以下只在专用QA运行，会创建报价和历史：

```bash
python3 tests/verify_notification_bounded.py --suite-dir /path/to/headless-tests --config /path/to/config.local.json --mode functional --accounts trader,observer --bonds 240210.IB --require-calculation --allow-qa-writes --report functional.json
```

30账号需预先有同等有效权限。先确认真实Base/Quote/Notification都完成就绪，再执行；空账号不能代表大数据性能。20只真实在库债券，每人每券一条，生成9000条逐对提醒（每人300条），不是9000条界面渲染行。

```bash
python3 tests/verify_notification_bounded.py --suite-dir /path/to/headless-tests --config /path/to/config.local.json --mode load --accounts load1,load2,load3,load4,load5,load6,load7,load8,load9,load10,load11,load12,load13,load14,load15,load16,load17,load18,load19,load20,load21,load22,load23,load24,load25,load26,load27,load28,load29,load30 --bonds <20只券码逗号分隔> --seconds 30 --seed-interval-ms 20 --p95-limit-ms 1000 --allow-qa-writes --report load.json
```

建数节奏、正式30秒混合负载和最后报量收敛分别记录。脚本还检查全部分页唯一性；清理失败会返回非零并保留.cleanup.json，须按日志补清理，不能删报告当作成功。沿用环境独立看门狗，禁止同时启动多个压测实例；本包不自动修改QA JVM或启动并发压测。

## QA仍需确认的边界

- 本包是QA候选，未部署生产，未做客户端页面验收、生产全天稳定性或24万报价规模验收。
- 活跃逐对提醒的工作集仍随配对数增长，不能承诺任意数量在4GB内；队列字节数是序列化大小，不等于堆占用。
- 保留QA GwServerWrapper的同步等待兼容入口；实际框架忽略DeferredReply。后台状态所有者仍同步访问数据库及传输层。本次不声称所有I/O已异步解耦或共享框架并发限制已全部消除。
- Quote全量价格快照仍未分页；两路来源也没有完整持久回放。真正缺口/溢出要恢复，不能通过忽略事件伪造READY。
- 128条/1MiB约束针对候选和内部事件分块，不是所有客户端视图UPDATE的硬上限；单条超大事件及传输层姓名补充可能越过软字节预算。
- 发布水位代表传输调用成功，不代表客户已收到；请核对现场断线重连、内部事件重放及原客户端缓存/页面一致性。

请回传合并提交、构建号、实际JVM参数、SOURCE_SYNC的READY/积压/拒绝情况、功能/性能报告及清理核对。本机完成和SMTP接受都不等于QA合并或验收。
