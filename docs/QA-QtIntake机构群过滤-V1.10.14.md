# QtIntakeSvr机构和群过滤：V1.10.14候选交付

## 目的与规则
用户要求过滤特定机构（例如长城证券内部报价），并追加指定群过滤；最终确认默认热加载周期为10秒。只改QtIntakeSvr，不改变前端、Common或QuoteSvr协议。


## V1.10.14 机构关键词与群号过滤（热加载）

`config/quote-filter.properties` 为 UTF-8，部署自动生成，两项默认留空，不过滤：

```properties
institutionFilter.keywords=
groupFilter.ids=
```

例如按机构过滤可设 `institutionFilter.keywords=长城证券`；按指定群过滤可设 `groupFilter.ids=123456,789012`（示例群号，部署前替换）。两种规则为 OR，命中任一规则就跳过这条输入报价，不入收件箱、不转发 QuoteSvr、不停止 QT 连接。

- 机构：原始 QT 机构全称18036或简称18037包含任一关键词，普通文本匹配，不是正则；多个词用英文或中文逗号分隔，去除首尾空白和重复项。
- 群：仅群聊 `18039=2`，精确匹配数字群号18136，与既有群路由的数字群号相同；不使用18474加密标识，不做部分匹配。单聊不按群规则过滤，但仍可按机构过滤。
- 在有效报价映射后、入箱前生效，仅针对后续接收的报价；已有报价及收件箱积压不追溯清理。FIX心跳、会话管理、发布回执不经过这两项业务过滤。
- `service.properties` 的 `quoteFilter.file=./config/quote-filter.properties`、`quoteFilter.reloadSeconds=10`；默认每10秒后台检查，接收线程只读内存规则；修改间隔/路径需重启。列表文件修改无需重启，两项校验成功后一起替换。建议临时文件写完后原子替换，避免读取编辑中间状态。
- 源码 Run/Debug 与 Salt 都包含完整配置。Salt common 三参数：`institutionFilterKeywords: ""`、`groupFilterIds: ""`、`quoteFilterReloadSeconds: "10"`。首次升级需按现有 Jenkins 流程打包并重启；以后热改列表。运行目录临时调整还需同步部署参数，否则下次部署会恢复模板值。
- 初始化/重载/停用：`component=QUOTE_FILTER state=READY/RELOADED`，包含两项当前值、启停状态、revision和耗时；输出INFO到控制台、主日志及启动日志。异常热加载：`RELOAD_FAILED` ERROR，保留上次有效规则和连接，同一持续错误不重复刷屏；恢复记录 `RECOVERED` 或 `RELOADED`。首次文件缺失/格式错误则初始化失败，不能伪装正常启动。
- 每条过滤报价：INFO `FIX state=FILTERED reason=INSTITUTION_KEYWORD/GROUP_ID`，包含requestId、quoteId、securityId、命中值及字段、群号、规则revision。两项都命中时机构优先记录一次。原FIX/DPS日志策略不变。

本机覆盖真实FIX连接、十秒热加载、后续正常转发、停用恢复、U41/U29回执及实际Log4j控制台/文件输出。下游QuoteSvr应答是测试替身；QA外部QT、真实QuoteSvr落库与客户端页面尚未验收。需在已授权测试群小样本回归，不能同时启动与QA同身份的本机FIX实例。


## 合并范围及依赖
- 前序交付：V1.10.13，163 UID1321041331，主仓df923c88之前的所有QtIntake交付为本次基线；已核对最新邮件，无新的QA源码回传。
- 本包为QtIntake增量源码、源码启动/Salt配置、测试及说明；补丁相对QtIntake模块根目录应用。先合并V1.10.11冲突不中断修复及V1.10.13日志配置；它们仍然有效，本包不重复替换。
- 保留QA分支的其他更新。有冲突以QA现有实现为准，按本说明合入两项过滤，不能整份覆盖服务配置或回退QA修复。
- 既有Java8、Maven、QuickFIX/J/Log4j、Common 0.1.1-SNAPSHOT依赖不变；Maven环境需已经具备原工程依赖和私服。不能只凭同名Common JAR判断内容，日志实现应包含此前V1.8.6交付。无新增第三方依赖、无数据库修改，不需DM/IBOR写权限。
- 前一任务Common文本过滤、Quote/Notification性能改动仍未完成验证，不混入本包，继续列为待验证/待交付；此前已发CRM清空补丁在QA漏合并及性能新基线回传待跟进。本次只完成新增QtIntake过滤，不把这些未完项视为完成。

## 增量Python回归
包内 `verify_qt_intake_filter.py` 为独立脚本，Python3.9+标准库；不依赖前次Python工具或整套headless测试集。它调用本次Java用例及已有QtIntake、群去重、冲突、真实FIX回环测试；不用外部QT账号，不访问DM/IBOR或业务数据库。测试在临时目录写入数据，有整体180秒超时看护，创建本机回环端口，非压力测试。

```bash
python3 verify_qt_intake_filter.py   --project /path/to/cgws-ficc-saletrading-qtintakesvr   --java-home /path/to/jdk8   --maven /path/to/mvn   --report qt-filter-result.json
```

依赖已经缓存时可增加 `--offline`。返回0才代表列出的用例全部通过；失败查看报告旁 `.log`。报告与完整本地测试日志只留在测试环境，不将原始业务日志回传进Git。Windows可以指定mvn.cmd和JDK路径。

## QA端到端待验清单
1. 默认两项空值，同一条真实QT报价正常入库/显示。
2. 填机构关键词，等待RELOADED，分别验证全称/简称命中，正常机构仍入库；过滤日志与实际未创建报价对应。
3. 只填真实测试群号，等待RELOADED，该群报价跳过、其他群和单聊正常。同时填两项时任一命中即跳过。
4. 清空两项，等待RELOADED，重新发一条新报价恢复入库；已有积压不追溯变化。
5. 临时错误配置应保留旧规则、明确ERROR并继续连接；恢复正确文件后明确恢复日志。
6. 同一QT连接上后续正常报价和发布回执正常，无断线、无重复建单。确认源码/模板最终生成路径及10秒周期。

请回复QA合并提交、部署版本、真实链路结果。候选源码不能视为QA已验收版本。

## 实际验证结果
- Maven package成功；全模块75项中65通过、10项既有数据库归属查询用例因未提供测试数据库而跳过。
- 随包增量Python37项全部通过，包括默认10秒的真实FIX热加载、机构和群命中过滤、恢复接收、单聊/相似群号/加密群标识不误过滤及发布回执。
- 两份真实Log4j配置：控制台/主日志/启动日志的初始化与热加载可见，过滤业务行主日志恰好一条，原值保留。源码/Salt默认及填值文件加载检查通过；Jenkins线上执行未验。
- 首次受限进程中FIX回环因Java NIO权限失败，改用获准的本机进程后通过；不是外部QT联调。全部测试未连接外部QT，无压力测试。


## V1.10.14补充：自动重连与运行中写盘故障恢复

用户追加明确要求：运行中的本地写盘失败不能主动断开FIX，不能永久停收，仍应尝试把报价发给QuoteSvr。此要求替代此前“写盘失败停止接入”的旧处理。

- 普通网络断线：源码与Salt的 `ReconnectInterval=5`，QuickFIX/J主动连接端自动重试登录。已用真实本机FIX套接字强制断线，验证同一接入实例自行登录并继续收取报价。这里5秒是重连间隔，和过滤列表默认10秒热加载是两项不同设置；不是保证网络恢复到业务可用必定5秒。
- 写盘失败：不调用receiver.close，不再保留阻止后续接收的storageFailed闩锁。有效新报价暂存内存，既有单线程转发器继续处理，沿用原requestId和owner重试。当前部署的SERVER_ROUTING_V1仍由QuoteSvr负责群路由/去重。
- 磁盘恢复：待发内存报价处理时重新尝试落盘；已处理回执尚未落盘时，转发线程即使没有新报价也每秒尝试补写。先前成功应答不会因为本地回执保存失败而立即再次发送。日志 `INBOX state=DEGRADED/MEMORY_BUFFERED/RECOVERED`，明确哪些报价尚未持久化。
- QuoteSvr暂不可用：原重试机制保留报价及身份，恢复后继续发送；磁盘失败不会额外阻止当前有效报价转发。旧FIRST_ELIGIBLE_V1本地群决策仍需原持久化条件，本次部署维持SERVER_ROUTING_V1。
- 边界：内存降级的待发内容和回执合计上限为8MiB序列化内容（不是JVM堆占用值），待发总条数仍受inbox.capacity约束；已完成的内存回执最多256条，达到界限先释放已完成回执。若待发缓冲也满，只跳过当前无法承接报价并明确ERROR，后续FIX继续接收，不停连接。进程退出会丢失未持久化的内存内容；磁盘旧pending在重启后可能重放，继续使用相同requestId由QuoteSvr幂等处理，不能宣称完全无损。
- 无效报价的拒收记录也写失败时，只告警跳过无效消息；后续有效报价照常处理。正常服务关闭仍会关闭会话，初始化无法读配置/取得目录锁等错误不伪装启动成功。
- 回归新增：磁盘写失败仍成功转发、恢复后新报价落盘、磁盘和下游同时恢复保留requestId与owner、回执空闲补写且不重复发送、满缓冲后继续接收、无效消息写失败不锁死。QA请用测试目录权限/容量故障恢复再核对真实下游落库。

## QA配置差异必须保留
已核对QA UID1321041323的config.yaml含QA.APP/PRD.APP两套FIX连接参数，本地源码模板只有QA.APP空覆盖。请应用补丁保留QA现有envs段，仅在common增加本次三个参数；changed目录完整文件仅供源码对照，不能整份覆盖QA配置。service.properties既有生效键一致、注释有差别，仍保留QA注释及其他更新。
