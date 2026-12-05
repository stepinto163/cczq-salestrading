# V1.10.20 报价内存热路径、后台保存与输出隔离

本包是Common、QuoteSvr、NotificationSvr的增量源码候选。前序发布V1.10.19；无前端或BondSearch Core修改。QA合并、部署、页面及长期验证尚未完成。

## 为什么改

此前报价请求虽然已把CRM移出锁，但仍同步访问数据库保存报价、回执、历史、群消息来源，并可能等待用户目录刷新及网络/日志输出。数据库或磁盘变慢会把报价处理拖住。

现在目录、当前报价、业务去重、当日回执、来源和群路由使用内存；SQL批次交给单独线程有序保存。短暂状态锁用于版本检查、内存原子提交和事件排序，不在锁内执行数据库、CRM、网络发送或日志写盘。历史页面和旧请求精确核查仍需要数据库，使用独立只读连接，在报价锁外完成。

## 内容及基线

- Common：StcUserDirectory启动全量快照，后台60秒刷新；姓名/用户ID/用户名/QT账号映射共享同一目录。未命中不回源，刷新失败保留旧快照。保留停用账号姓名搜索及QT账号唯一性规则。
- QuoteSvr：群路由后台刷新；当日六字段业务去重和回执内存判断；异步保存报价、历史、事件、分组/关注、来源/群回执；推荐查询锁外执行，反馈先更新内存再后台保存。
- QuoteSvr：独立有界推送队列；正常保持顺序，积压溢出沿用既有RESET/序列重同步。非无限缓存，不新增协议字段。
- QuoteSvr：日志异步包装，DPS仍在主日志。用户明确选择满队列丢日志、业务优先；恢复写入后按输出端记录ASYNC_LOG的dropped及totalDropped。
- NotificationSvr：接入统一用户目录缓存，关闭时释放；旧DPS双文件测试改为既有主日志约定。没有重构Notification本身的持久化热路径。

本地backend分支codex/quote-memory-hotpath-20261205，目标66f4365d（功能实现7fcc2031，后续仅注释/记录）；累计包含857fae52、a97e40b7、6d9bc2db及7fcc2031，补丁从93ffa494之后生成。

QA补丁验证基线：邮件UID1321041323回传原件，叠加已发送V1.10.13日志配置、V1.10.16 Quote及V1.10.18 Common/Quote改动；CRM继续沿用V1.10.19。保留QA原有Common额外3个公共接口及中文注释。原Quote补丁因中文注释上下文不同不能直接应用，交付补丁已重新适配并正反检查。

**必须先核对V1.10.13日志配置已合并。** QA旧源码未含主日志归并，直接叠加本轮类名替换曾导致dpsMessages残留引用，试合并测试已发现并修正基线。本包changed目录包含最终完整日志配置，合并后以该配置核对根logger、DPS payload指向主文件及异步类。QA既有路径/滚动格式保留，不覆盖其他环境参数。

## 构建与发布

1. 先合并构建Common0.1.1-SNAPSHOT；清理旧包中重复Common版本，沿用既有Jenkins清理部署规则。
2. 用新Common构建QuoteSvr、NotificationSvr。源码control/config与Salt模板均随包；由Jenkins生成正式配置，不手工复制本机测试配置。
3. 正常停止旧Quote并确认退出，发布新Quote JAR和配套日志配置后启动。不得让新日志配置单独配旧JAR（异步Appender类在新Quote中）。更新Notification及其Common。
4. 确认STC_USER_DIRECTORY、QT_GROUP_ROUTING、QUOTE_PUSH、QUOTE_PERSISTENCE及既有基础数据均READY；目录构造完成不代表所有上游就绪。
5. 检查ASYNC_LOG、QUOTE_PERSISTENCE RETRYING/RECOVERED/FENCED及QUOTE_PUSH RESET_SENT告警。异常先保留实例内存和日志，不直接强杀有未保存积压的进程。

无需修改ATS/GW或前端协议。启动自动增加quote_write_batches及metadata写入代次；批次表正常仅保留当前待判定批次，防止每次保存积累一行。现有业务表结构不重建。

新增配置（源码与Salt同名）：

|位置|配置|默认值|作用|
|---|---|---|---|
|Quote/Notification service.properties|userDirectory.reloadSeconds|60|小表全量刷新间隔|
|Quote service.properties|persistence.queueCapacity|1024|保存批次数上限，含正在保存批次|
|同上|persistence.maximumQueuedBytes|67108864|保存队列字节预算|
|同上|persistence.retryMillis|1000|失败后重试等待|
|同上|persistence.historyKeyMiB|64|历史键摘要固定内存|
|同上|push.queueCapacity|4096|推送队列条数|
|同上|push.maximumQueuedBytes|67108864|推送队列字节预算|
|Quote log4j.ini每个输出端|QueueCapacity|2048|异步日志条数|
|同上|MaximumQueuedBytes|8388608|每个日志输出端的字节预算|

群路由继续使用现有groupRouting.reloadSeconds，不改变QA已配置的间隔。

## 行为边界

- 新请求在内存接受并排队后返回；历史库可能短暂落后。正常停止等待队列保存，未排空会报错，不当作成功关闭。
- **断电、强杀或主机故障发生在后台提交之前，尚未保存的已接受更新可能丢失。** 本包不是跨节点内存复制方案，不承诺该窗口零丢失；不因本次改动宣称完成主从验证。
- 保存队列满：新写入返回1009，内存业务状态不发布；已接受批次保留按序重试，不丢报价，也不借业务线程同步写库。调用方继续沿用原requestId重试规则。
- 旧requestId仍保留返回原结果的保证。启动扫描历史键建立固定大小摘要；摘要未命中新请求不查库，命中后用独立线程精确核查，不能把摘要误命中当重复。历史数量很大时启动扫描耗时仍需QA测量。
- 推送队列满：当前报价状态与保存不丢，通过既有RESET协议要求订阅者重新同步；中间推送不是永久保存队列。真实长时间网络故障后的Notification和桌面重同步仍需QA验证。
- 日志队列满：仅丢日志并计数，正常字段原值、完整主题、既有字节上限与心跳开关不变。输出端一直堵塞时告警也只能等恢复后写出。

## 已执行验证

- Quote 147项功能测试通过，0失败/跳过；排除既有远端RequestParserTest，未运行Benchmark。覆盖数据库阻塞、旧请求阻塞、跨日重启、去重、还原一次、日终不写未确认历史、队列满重试、批次幂等及代次保护、日志阻塞计数、推送顺序与恢复。
- 单用户真实网关46请求31检查通过，6条数据库核对/清理；最慢54.3ms。
- 经用户确认电脑响应后30独立用户810请求600检查通过，120报价数据库核对/清理；创建P95约119ms、修改67ms、查询27ms、CRM286ms；全程最慢375ms。Quote堆3GB，30专用账号已删除。仅短时混合，不代表持续容量。
- 真实库写入阻塞+网关订阅最终27请求50检查，10条实际推送，最慢33.7ms；阻塞期间确认报价未落库且更新价格已到订阅连接，解除后固定列及连续事件顺序正确。
- QA试合并Common15、Quote13、Notification2项通过。QA0.1.1父POM/Core依赖未提供本机缓存，临时验证POM引用已有0.1.0依赖；交付POM不改。此项不是QA完整流水线构建。
- 初次QA日志检查失败原因是未叠加V1.10.13；补齐后通过。测试初始化既有无appender警告保留。未把失败轮称为通过。

## 增量Python测试

包内仅本轮两个脚本，不发送整套测试集。已有依赖：Python3、psycopg2、psutil；纯Python网关使用已交付V1.10.4的ficc_console.py，无C#工具、无新SDK。组件脚本另需JDK8、Maven及现有项目依赖；先构建安装本轮Common。

沿用既有私有JSON配置：gateway.host/port，accounts.trader.username/password，databases.ficc.dsn/schema，allowWrites=true。示意结构不含凭据：

```json
{"gateway":{"host":"QA网关地址","port":12345},"accounts":{"trader":{"username":"测试账号","password":"测试密码"}},"databases":{"ficc":{"dsn":"既有psycopg2连接串","schema":"ficc_async_qa_test"}},"allowWrites":true,"faultIsolationSchema":"ficc_async_qa_test"}
```

上例端口12345是示意值，需替换为QA实际端口，配置保存在QA本地，不放交付或邮件。

正常功能验证：

```bash
python3 verify_quote_async_persistence.py --config qa.local.json --gateway-script ficc_console.py --quote-service QuoteSvr --report async-result.json
```

故障验证仅在**独立Quote实例及独立ficc_async_* schema**上运行，不能锁生产或共享QA报价表。额外设置faultIsolationSchema与schema完全相同：

```bash
python3 verify_quote_async_persistence.py --config qa-isolated.local.json --gateway-script ficc_console.py --quote-service 隔离Quote服务名 --report blocked-result.json --block-test-database
```

脚本单用户、90秒独立看门狗；数据库锁设置15秒空闲超时，退出回滚。真实创建/修改/Refer/Unrefer、同请求重放、订阅推送、固定列与事件序列检查；结束经接口删除测试报价。失败报告保留quoteId供清理，禁止预先补写上游字段。

增量组件与故障边界：

```bash
python3 verify_quote_memory_components.py --backend-root 后端组件父目录 --config qa-test.local.json --java-home JDK8目录 --maven Maven执行文件路径 --report-dir 新的结果目录
```

每组件最大测试堆768MiB、Maven512MiB、120秒看门狗；数据库账号需能创建/删除随机测试schema，不能使用生产数据库。覆盖目录刷新、群路由、保存/日志/推送队列、重启/换日；组件结果不能替代真实网关结果。

30用户短测沿用已发V1.10.18 verify_crm_outside_lock.py和30独立测试账号；需先确认环境响应再执行，不能自动加压。

## QA回邮要求与未完事项

请回邮三组件合并提交、实际部署版本、READY/错误日志、两个增量脚本结果，以及真实QT群路由/重复消息、报价确认与行情推送、Notification重同步、正常停机排空结果。页面由前端同事验，不打包客户端源码。

当前未验：QA部署、桌面缓存/页面、真实网络长故障恢复、长期容量、百万级历史键启动、两进程主从。原历史期限查询优化、QtIntake1009重试及五服务HA等旧待办继续保留，本包不宣称完成。
