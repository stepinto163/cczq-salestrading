# QtIntake内存与重复展开整改 V1.10.74

状态：本机验证完成，已发送163 UID1321041547并核验附件；QA合并/部署/验收未确认。前序服务版本V1.10.73（163 UID1321041544）；UID1321041546仅是内存诊断，不是服务发布。

## 修改范围

- 同一冻结Parser决定完成全部子报价持久入箱后，短期复用展开结果；不再对每个父FIX重复生成整组子报价。每条FIX的接收身份、父处理摘要、对比记录仍保留。仅减少重复展开和对应子项重复日志。
- 群请求完成缓存增加条数、估算字节和TTL上限。淘汰不删除持久决定；后台按原消息键/行键恢复原requestId、归属和报文，不能当新报价重新分配。
- 群归属及旧键兼容关系改用紧凑持久投影；启动按128行游标恢复兼容索引，不把当日全部完整请求留在内存。
- Parser关联目录只保留匹配所需8个字段，原文仍完整留在数据库。恢复按256行游标读取；不再先创建完整原文List。
- 群缓存、Parser结果缓存、展开提示和关联索引每秒独立维护，空闲/数据库故障不阻止过期或换日回收。处理中任务、未落盘审计、Inbox待转发消息不按日期删除。

前端、Parser字段解析、群去重键、报价归属规则、Quote请求字段及幂等ID不变。未包含QT上行更新/撤销接口。

## 配置

以下配置已同时写入源码与Salt部署模板，重启生效；没有要求QA手工复制example。

| 配置 | 默认 | 用途 |
|---|---:|---|
| `groupRouting.cacheMaxEntries` | 2048 | 已完成群决定最大条数 |
| `groupRouting.cacheMaxBytes` | 16777216 | 群完成缓存估算字节上限 |
| `groupRouting.cacheTtlMillis` | 600000 | 群完成/首接收人缓存固定TTL |
| `groupRouting.ownerCacheMaxEntries` | 16384 | 首接收人缓存最大条数 |
| `groupRouting.ownerCacheMaxBytes` | 4194304 | 首接收人缓存估算字节上限 |
| `groupRouting.pendingMaxBytes` | 33554432 | 未完成群裁决任务估算字节预算；满时留Inbox重试 |
| `parserCompensation.targetMaxBytes` | 67108864 | 当日关联索引估算字节上限，另保留原条数限制 |
| `parserCompensation.expansionMaxEntries` | 1024 | 已完成展开提示最大条数 |
| `parserCompensation.expansionMaxBytes` | 16777216 | 展开提示正文估算字节上限 |
| `parserCompensation.expansionTtlMillis` | 600000 | 展开提示TTL |

字节预算是保留内容估算，不等于JVM实际堆大小；条数约束同时限制容器开销。关联索引满时保持原有`INDEX_INCOMPLETE`语义，不擅自确定撤价目标。

## 数据库兼容

QtIntake启动在原`db.schema`下自动创建两张小投影表；不新建schema，不删除原决定，不触碰DM/IBOR。需保留原FICC数据库账号的建表/注释权限。

| 表 | 字段 | 含义 |
|---|---|---|
| `qt_group_message_owners` | `message_key`（主键） | 原群帖去重键 |
| 同上 | `receiver_qt_account` | 原决定保存的归属QT账号 |
| `qt_group_decision_aliases` | `message_key,row_key`（联合主键） | 现行群帖键和报价行键 |
| 同上 | `stored_message_key,stored_row_key` | 指向`qt_group_deliveries`内的旧版决定 |

这些是持久去重/兼容依据，不是每日清空的内存缓存。升级保留既有Inbox、Parser决定目录及数据库；回滚旧版本也不删除这两表。旧记录全量正文仍留在原表。

## 增量测试

入口`tools/verify_qt_expansion_reuse.py`，Python3标准库，无C#。需要V73已有Maven依赖/父POM/Common、JDK8、Maven和仅本机测试PG。无需客户端账号，不连接真实QT。脚本调用源码中的Java测试，不能把这类回归称为真实服务端到端。

```text
python tools/verify_qt_expansion_reuse.py memory --maven <mvn路径> --java-home <JDK8目录>
python tools/verify_qt_expansion_reuse.py replay --fixture <私有历史fixture.json> --maven <mvn路径> --java-home <JDK8目录>
```

先设置`FICC_TEST_PG_URL`、`FICC_TEST_PG_USER`、`FICC_TEST_PG_PASSWORD`；只允许localhost/127.0.0.1。测试使用随机独立schema并清理，不在业务schema运行。用例内有目的、输入、预期注释。`memory`覆盖容量/TTL/连续逻辑日、跨日挂起Parser、审计DB恢复、缓存淘汰后原归属与ID、旧键升级、部分展开重启、原Inbox文件故障及归档恢复。

生产历史fixture仅本机保存，不随包传播原始日志或账号。`prepare --log <tar.gz> --out <本机路径>`可从此前完整早间日志重新整理833条；超大全天日志不能假称已经全部回放。

JVM增长诊断另见`tools/diagnostics/qtintake_memory_probe.py --candidate --growth`及原运行说明。它默认依赖本项目本机目录，必须在隔离环境、独立看门狗下执行；Parser/Quote为替身，GC/dump仅针对该合成测试JVM，禁止在生产运行。

## 验证与边界

已通过79项组件/隔离PG回归（零失败、零跳过），覆盖连续30个逻辑日回收、空闲换日、跨日未完成Parser/审计、缓存淘汰后原归属与ID、旧键升级、部分展开重启及归档重放。

833条生产早间FIX回放，接收833、对比500、入箱500、发送158、群重复抑制342全部不变；重复子项重放5694→0，427次复用已完成展开。这是同份候选开启/关闭展开提示对照，Parser实录/Quote替身，不能冒充服务端到端。

| 同档隔离JVM指标 | 修改前 | 修改后 |
|---|---:|---:|
| 294条父FIX的派生入箱尝试 | 28812 | 294 |
| 最终发送报价 | 294 | 294 |
| 3038笔新增后GC保留堆 | 97.26MiB | 34.35MiB |
| 候选3038笔峰值RSS | — | 148.04MiB |

256MiB最大堆、单在途，候选最小空闲3.92GiB，无看门狗触发。关联索引在边界内仍随新报价增长；群完成缓存及展开提示分别在约16MiB估算边界稳定。此实测约5分钟，不是真实30天浸泡；不能保证生产永不OOM。生产实际Jar/堆参数仍未确认。完整聚合证据见`docs/test-results/qt-memory-fix-20261225.json`。

首次53项中旧键恢复失败，修正持久别名后通过；首次生产回放误用当天时钟触发既有跨日绕过，注入原日志日期后通过，没有补改输入字段。完整服务链路的最终状态见下文补充。

- 未完成消息保留原Inbox机制，包括容量调小后恢复旧积压；不能通过删待处理消息来满足缓存上限。历史异常超配目录的全量路径索引仍是独立整改项，当前只保留路径、不全量加载请求正文；正常接收原有capacity及1024派生槽位不变。
- 此轮不改变既有文件持久化/转发等待模型。现有Inbox同步文件操作及后台转发器等待路由/下游的架构债务仍需单独整改，不将本轮描述为整个热路径已实现纯内存异步。
- 参考资料、用户目录和群路由快照继续后台刷新、失败留旧，不在零点清空有效配置。业务成功回执仍保留断线失效机制。

## 真实服务链路结果

本机真实FIX套接字→候选QtIntake→山证Parser生产包/真实Cal→QuoteSvr→真实网关推送及get查询→PG核对通过。FIX发送端为本机测试对端，没有占用外部QT或改生产数据；没有替造Parser返回字段。群完成/归属缓存限为1条，强制发生淘汰。

- 同群两账号、6条父消息：只有一次Parser调用，双边两笔报价，价格/券/量/方向/归属在实际推送、查询及落库一致。
- 将真实Parser应答延迟3.5秒：3秒超时回退QT；迟到后另一个接收副本沿用原决定，不再生成第二笔。
- 同文单聊两账号：各自一笔，不被群去重合并；完整FIX重放没有新增报价。
- QtIntake真实进程重启后，再发同条FIX及同组新父消息：原5笔不变，额外Parser调用0。持久群决定恢复日志正常。
- 包含重启重放共13次FIX接收，13条接收档案都有用户名，2个接收账号；11条采用决定保留（完全重复事件复用原决定），没有要求一条重复FIX再创建新决定。

初始化期间两次内存保护停止的失败记录保留；最终顺序启动并回收初始化垃圾后通过。临时测试GC参数/配置已恢复，本轮Java/WSL/代理全部退出，原本机PG保持运行。5笔带唯一测试标记的报价与相关档案仅保留在既有隔离schema供复核，不在业务或生产schema。未做客户端桌面展示、外部QT平台实连或生产多日浸泡，不能据此宣称这些也通过。
