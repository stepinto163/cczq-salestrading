# QtIntake接收报文结构化存储 V1.10.36

## 最终要求与边界

用户要求新增表，保存收到的原始报文结构化结果，供其他业务读取，异步落盘。确认数据库长期不可用、队列满时业务优先，缺失记录计数告警。随后用户明确反对将业务字段藏在JSON中，因此最终39个已知业务字段全部展开成表列，**没有structured列**；早期JSON草稿未交付、未部署，不能沿用。

表为现有`db.schema`下的`qt_received_messages`，部署时沿用QA/生产的FICC连接与schema，不写STC、DM或IBOR，不硬编码schema或新建另一个schema。业务字段全部为text，保存QT字符串原值：不换报量单位、不把6转换成FICC清算枚举、不补券码市场、不用路由后的姓名替换接收人。缺失为NULL，零值和空字符串原样保留。

记录从QuickFIX `fromApp`入口、报价映射/过滤/去重前采集。包含S、U49、U29及其他交付到应用回调的类型，也包含无价、双边、撤销和当前报价流程忽略/拒绝的应用消息；不记录fromAdmin登录、心跳等会话管理消息，不修改原报价/Refer业务规则。FIX协议栈未交付给fromApp的损坏帧不在本表范围。

一条表记录=一次应用报文接收；双边仍一条记录，各侧字段独立。QT同一报文重发可留下多条接收记录；receive_id只保证本次接收的后台重试不重复插入。此表不是FICC报价表、已确认表、转发成功回执，也不是无损事务消息队列。

## 完整表结构（48列）

|字段|类型|含义|
|---|---|---|
|`record_id`|bigserial PRIMARY KEY|数据库记录号，不是报价ID或全局提交水位|
|`receive_id`|uuid NOT NULL UNIQUE|一次接收编号，后台重试不变，QT重发另记一次|
|`instance_id`|uuid NOT NULL|进程启动实例编号|
|`receive_sequence`|bigint NOT NULL|本实例接收入队顺序，丢记录可能有间断|
|`received_at`|timestamptz NOT NULL|本机收到应用报文的时间|
|`stored_at`|timestamptz NOT NULL DEFAULT clock_timestamp()|入库时间，不表示报价生效|
|`session_id`|text NOT NULL|FIX会话|
|`msg_type`|text|原35报文类型|
|`fix_sequence`|text|原34会话序号|
|`poss_dup_flag`|text|原43重复发送标记|
|`receiver_qt_account`|text|原18004接收QT账号|
|`receiver_user_id`|text|接收时STC用户ID，不是路由后归属人|
|`receiver_username`|text|接收时STC登录名|
|`receiver_name`|text|接收时STC显示名|
|`receiver_mapping`|text|接收时用户目录匹配状态，不回查或伪造姓名|
|`external_quote_id`|text|原117意向编号，可为占位值，不是FICC报价ID|
|`negotiation_id`|text|原18033协商编号|
|`group_number`|text|原18136群号|
|`group_id`|text|原18474群标识|
|`institution_name`|text|原18036机构名称|
|`institution_alt_name`|text|原18037机构备用名称|
|`contact_name`|text|原18006对手联系人名称|
|`sender_name`|text|原18003发送人名称|
|`security_code`|text|原48券码，不补市场|
|`security_name`|text|原55券名|
|`market_code`|text|原100市场代码|
|`side`|text|原54方向，双边y原样保留|
|`trans_type`|text|原18045操作类型，含撤销Z|
|`source_time`|text|原60业务时间字符串，未擅自转换时区|
|`quote_text`|text|原18026报价原文|
|`bid_price`|text|原132买价，保留字符串精度及原值|
|`offer_price`|text|原133卖价，保留字符串精度及原值|
|`bid_quantity`|text|原134买量，不换算万元，零值原样保留|
|`offer_quantity`|text|原135卖量，不换算万元，零值原样保留|
|`bid_price_type`|text|原18042买价类型，不映射FICC枚举|
|`offer_price_type`|text|原18043卖价类型，不映射FICC枚举|
|`settlement_type`|text|原63通用清算速度，包含6原样保留|
|`settlement_date`|text|原64明确清算日期|
|`trade_date`|text|原75通用交易日期|
|`bid_trade_date`|text|原18166买方交易日|
|`bid_settlement_type`|text|原18167买方清算速度，不以通用值覆盖|
|`offer_trade_date`|text|原18168卖方交易日|
|`offer_settlement_type`|text|原18169卖方清算速度，不以通用值覆盖|
|`operator_type`|text|原18035操作人类型|
|`chat_type`|text|原18039聊天类型|
|`counterparty_id`|text|原18058对手标识|
|`fix_fields`|jsonb NOT NULL|完整header/body/trailer字段及递归groups，含未知tag；仅用于补充追溯|
|`raw_fix`|text NOT NULL|完整入站FIX原文，保留SOH分隔符，不用日志截断正文|

`fix_fields`仅作完整tag/递归重复组补充追溯，包含header/body/trailer各自的fields数组与groups；未知字段不会因未建具名列而丢失。字段顺序以`raw_fix`为准。raw_fix为QuickFIX保留的完整入站字符串（含SOH），不是日志截断内容；不等同于网络抓包原始字节。

## SQL读取例子

```sql
-- sales_trading仅为生产配置示例；实际请使用db.schema。
SELECT received_at, receiver_username, receiver_name,
       security_code, market_code, side, bid_price, offer_price,
       bid_quantity, offer_quantity, settlement_type, settlement_date,
       trans_type, quote_text
FROM sales_trading.qt_received_messages
WHERE received_at >= TIMESTAMPTZ '2026-12-08 09:00:00+08'
ORDER BY received_at DESC, record_id DESC
LIMIT 100;

SELECT received_at, external_quote_id, receiver_name, quote_text
FROM sales_trading.qt_received_messages
WHERE external_quote_id = '2026120753000000559'
ORDER BY received_at, record_id;
```

例如双边输入`54=y,132=1.8700,133=1.8675,134=10000000,135=0,63=6,64=20261210`，对应列仍为上述字符串，不丢零报量，不把未来清算改成T+1。

此前用户给出的撤销报文`117=2026120753000000559,18045=Z,18026=ref 21广东95(173881.IB) Ofr`没有48、18136：external_quote_id/trans_type/quote_text有值，security_code/group_number是NULL，不从原文猜值。接收用户字段取本机已加载目录在接收时点的映射；未匹配明确receiver_mapping，姓名不伪造。

## 异步写库和故障策略

- FIX回调仅构造内存副本、非阻塞尝试入队；不访问DB/文件，不等待Future，不在队列满时改为调用线程写库。已有报价inbox和业务转发逻辑不改，不能据此声称全服务原有同步I/O已全部整改。
- 专用`qt-received-message-store`单线程后台初始化DDL、分批事务写入；源目录与Salt模板包含相同参数。入队不等于落库成功，状态接口单独报告ready/accepted/persisted/pending/lastPersistedAt。
- 缓冲同时限制条数和估算字节，已经取出准备提交的批次也计入上限。默认4096条/32MiB，单条副本上限1024KiB，批次100，100ms刷新，失败1000ms重试。字节预算是字符串及对象余量估算，不是精确JVM占用承诺。
- 数据库暂不可用保留已入队记录，恢复后使用同一receive_id重试；连接/读取/SQL均有超时。队列满、单条超限、复制异常明确分别计数；单条永久数据错误隔离后继续后续记录，不永久堵队。不会断FIX或阻止原报价流程。
- 建表失败或连接未就绪明确ready=false并ERROR，后台恢复后才READY。写库失败不假称成功；无动态创建错误schema。现有表必须与本版DDL一致。SQL资源随jar发布，无手工example复制步骤。
- 正常停机先停止FIX，后台有界尝试清空缓冲，再关闭连接；若磁盘/DB仍有问题，报告pendingUnconfirmed。强杀/掉电或内存队列未写完可能丢接收档案，属于已确认的业务优先取舍，不能承诺exactly-once或崩溃无损。
- 状态`receivedMessages`：enabled、ready、accepting、instanceId、accepted、persisted、pending、bufferBytes、dropped、oversized、captureFailed、permanentFailed、writeFailures、lastPersistedAt。计数按进程启动清零，监控需采集；告警键`QT_RECEIVED_STORE`的RETRY/RECORDS_LOST/ROW_DISCARDED/STOPPED。正常运行零丢失不代表历史故障无缺失。

```properties
receivedMessages.enabled=true
receivedMessages.queueCapacity=4096
receivedMessages.maxBufferMiB=32
receivedMessages.maxMessageKiB=1024
receivedMessages.batchSize=100
receivedMessages.flushMillis=100
receivedMessages.retryMillis=1000
```

本表按接收时间/接收用户/外部意向/群号建索引，无全量内存历史缓存。当前不自动删除数据，保留周期需由业务确定；其他业务查询应限定时间和分页。record_id不保证多进程/事务的提交顺序，不能直接当绝不漏数的CDC水位；新增消费者的增量一致性需求另行定义，不擅自承诺。

## 合并与验收

前序全局交付V1.10.35。QtIntake组件以根仓c7fdd81e中现有V22/QA1350合并后源码为基线，最新组件提交c00cac4d/be4cd7c2；本次只修改QtIntake和本轮测试说明，不覆盖其他服务最新分支。源分支codex/qt-raw-message-store-20261208。QA若有更新，保留必要本地修改并回传差异，勿整文件覆盖。源码本机提交不等于QA合并；本包不部署生产。

生产/QA沿用当前DBPoolConfig/SalesDBConfig引用以及db.sourceName/db.schema，不改变数据库配置命名或POM/Common。Jenkins自动渲染新增参数，jar必须包含db/qt-received-messages.sql。应用账号需对已配置FICC schema具备建表、COMMENT和INSERT权限；其他业务按需授予SELECT，本包不自动扩大权限。

增量脚本`tests/verify_qt_received_messages.py`只读既有真实记录，**无需客户端登录账号**，需要FICC数据库只读账号。Python3.9+及`psycopg2`（或兼容的psycopg2-binary），这是数据库读取依赖，不使用C#或前端。脚本每个用例有目的/输入/期望注释。

```text
python tests/verify_qt_received_messages.py --self-test
# 使用现有测试连接配置设置FICC_RECEIVED_TEST_DSN，不把密码写进交付文件。
python tests/verify_qt_received_messages.py --schema sales_trading --since 2026-12-08T16:00:00+08:00 --minimum-rows 1 --report qt-received-result.json
```

先确认实际部署后有应用报文到达，再运行；不足样本记BLOCKED，未观察到的双边/撤销/远期/无价/U49在uncovered明确列出。脚本不制造生产消息、不触发客户端确认。真实FIX回环+本机PG验证与外部QT/QA用户目录/现场部署必须区分，后者仍需QA回传。故障注入仅在隔离测试环境执行。

## 本机实际验证结果

60项定向测试全部通过（含11项新增），无跳过；本机真实FIX TCP接收4条普通/REF/U49/被过滤双边远期，4条均写入真实隔离PG，仅普通报价进入原业务inbox。随包Python直接读取这4条，48列结构及全部原值校验通过，双边/远期/无价/撤销/U49均有实际样本；工具自身6项自检通过。验证SQL初始化失败恢复、写库失败重试、同次写重试幂等、重复接收独立记录、单行坏数据隔离、条数/字节上限、停机收尾；Jar中SQL及3个新类存在，QA/PRD模板新增参数渲染与源码配置一致。

首次回归因受限环境拒绝TCP连接未完成；另发现停机时执行器丢弃立即收尾任务，已修正并回归通过。这些失败不隐去。测试仅本机低负载、512MB、独立120秒看门狗；测试schema及PG已清理/停止。正式Jenkins包、外部QT、真实STC目录和现场其他业务读取尚未验，交付候选，请QA回传部署及真实样本报告。
