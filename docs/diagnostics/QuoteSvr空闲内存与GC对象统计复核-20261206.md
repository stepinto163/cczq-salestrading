# QuoteSvr 空闲内存与 GC 对象统计复核

## 范围与证据

- 用户补充：周五傍晚启动后基本无业务，周六无人使用。因此不再把查询、视图操作累积列为本次老年代上涨的首要解释。
- 周五生产源码基线：V1.10.16 / a711af678632571c2d6eb569199e12322a331ac5。复核使用 `.tmp/friday-memory-audit-20261206/iteration1` 固定源码；当前开发工作区不是本次生产源码基线。
- 用户提供 `C:/Users/loong/Downloads/Home-5.zip`，内含两份对象直方图及三份转储摘要，没有 HPROF 本体。摘要记录生产 PID 2295319，2026-12-06 23:15:09 执行 live dump 成功，命令耗时 8 秒；该耗时不能直接当成精确 STW 时长。
- 本次只读源码和用户已采集文件；未启动服务、施加负载、再次触发 GC 或修改产品代码。之前用户叫停后的 dump 邮件未发送，本次不把用户提供的采集说成本方执行。

## 已有证据支持的结论

摘要记录 Full GC 后老年代从 2107.6 MiB 降至 1126.9 MiB，回落 980.7 MiB，约 46.5%。以之前确认的老年代容量 2304 MiB 计算，使用率从 91.47% 降至约 48.9%。此前高占用中有大量可回收对象，不能把 91% 直接解释成 91% 的永久存活数据。

下表来自整个 Java 堆的直方图，并非只统计老年代：

| 对象 | before 数量 | after 数量 | 判断 |
|---|---:|---:|---|
| BondSnapshot | 2 | 1 | 旧 Core 快照已回收 |
| BondRow | 268898 | 134415 | 额外一代债券对象基本被回收 |
| ReferenceRecord | 214592 | 134414 | 转换后的债券资料仍保留约一份全量 |
| FiccBaseDataClient.CachedRow | 214592 | 134414 | 原始基础资料仍保留约一份全量 |
| FiccBaseDataClient.Snapshot | 424 | 2 | 多次刷新产生的旧快照包装可回收 |
| ReferenceData.FilterCache | 4 | 1 | 未见持续保留多代过滤缓存的证据 |
| PostgreSQL Tuple | 154378 | 直方图未列出 | 大批 JDBC 结果对象可回收 |
| NioEventLoop | 2308 | 2308 | 与本次回收无关的常驻对象，需核对初始化配置 |
| NioEventLoopGroup | 7 | 7 | 单次样本不能据此认定连接泄漏 |
| java.lang.Thread | 128 | 88 | 2308 个 EventLoop 对象不等于 2308 个运行线程 |

整个堆的直方图浅大小总和从 2552597320 字节降至 1187506728 字节。该数字与老年代使用量不是相同统计口径。

GC 后的主要浅大小包括：字符数组 266819320 字节、LinkedHashMap.Entry 251681840 字节、byte[] 167443672 字节、String 149104920 字节、Integer 67388576 字节、HashMap.Node[] 57234112 字节、ReferenceRecord 50539664 字节、BondRow 39786840 字节。不能仅根据类名把全部字符串、字节数组归属到某个业务缓存；需要 HPROF 的引用关系才能精确归因。

## 与无人使用仍分配内存对应的代码路径

以下路径均相对上述固定源码的 iteration1 目录。

1. `cgws-ficc-saletrading-bondsearch-core/.../BondSearchHost.java` 的 scheduleRefresh：默认每日 07:30 调用 `engine.reload(snapshots.get())`，周期 24 小时；不以源数据水位变化作为是否重建的条件。运行配置可以覆盖时间，不能把默认值当成生产已核实值。构建新快照时旧快照仍在提供查询，因此存在新旧两代同时驻留的峰值。
2. `.../load/OnshoreFilterTableLoader.java:311` 的 selectInto：只设置 `setFetchSize(5000)`，此方法没有关闭连接的自动提交。不能依据 fetchSize 就声称此 PostgreSQL 查询必然是流式读取。此次 before 中大量 Tuple、after 中消失，与临时结果集占用相符；尚未把这些 Tuple 的调用来源通过引用链定位到该方法。
3. `cgws-ficc-saletrading-common/.../client/FiccBaseDataClient.java`：默认每 60 秒检查更新，零增量复用旧 rows；不能说每分钟全量复制。但跨日即使版本未变也触发 changed，SnapshotReader 按日期判定旧记录不可复用。
4. `.../ReferenceData.java` prepareFilterCache：跨日触发整批 ReferenceRecord 转换，随后 QuoteResource.prepareReferenceCache 调用字典预热；buildCatalog 再逐券生成临时 JSON 并扫描字段。prepareFilterCache 的旧缓存是局部变量，不保存版本历史；新 preparedCache/filterCache 通常指向同一对象，不应重复计为两份全量。
5. 常驻结构确有多种表示：Base 的 JSON/CachedRow、ReferenceRecord、Core 的 BondRow 和索引。Core 枚举索引使用 List<Integer>，逐条装箱，也增加对象数量。其内存不取决于有人是否打开页面。GC 后上述三类债券记录都约 13.4 万，支持常驻全量资料的解释；仍不能据此认定全部 1.1 GiB 都合理或都属于资料。
6. DmUpdateWatcher 默认每 300 秒只读水位及数量，保存一个最新 State；不是每五分钟保存一份完整源表。ViewService.referencesChanged 在没有 stream 时不构造用户视图；heartbeat 仍发送事件心跳，但不能因此认定存在无界积压。

## 当前判断与边界

- 现有证据更支持“常驻全量资料 + 后台重载/转换产生的大量可回收对象”，不支持“周末无人使用仍永久保留多代债券缓存”的判断。
- 未证明整个进程不存在泄漏；单次 GC 也不能保证明天不会 OOM。刷新峰值和交易负载仍需预算。
- 2308 个 EventLoop 值得核对底层网络库的 CPU 派生线程数、初始化次数；目前只有本地 STC 包装层源码和一次直方图，不能宣称已定位该项根因。
- 此包没有 HPROF，尚未完成 retained size / GC root 分析。无需重新采集即可先分析服务器已生成的那份文件；是否传回及分析另行安排。
- 本次无产品改动、无发版、无新增压测。文档已归档；本轮复核尚未邮件同步 QA。

后续更正：已完成用户授权的本机空跑复现，详见《QuoteSvr旧版空闲刷新本机复现-20261206》；本报告及复现结果已163同步QA，UID1321041362。
