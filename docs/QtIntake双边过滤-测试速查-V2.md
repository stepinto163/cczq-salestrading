# QtIntake 双边过滤与原文关联：测试速查 V2

适用版本：**V1.10.85**；适用基线为12月25日生产代码加V1.10.84双边过滤。

## 1. 解决什么问题

山证 Parser 对同一段原文解析出**同券 Bid 和 Ofr 两边报价**时，忽略该券的全部报价行，不发给 QuoteSvr；同段原文中的其他单边券正常处理。例如：A券 Bid + A券 Ofr + B券 Ofr，最终只接收 B券 Ofr。

只作用于成功采用的 Parser 结果；QT模式、Parser失败回退QT和撤价待确认规则不变。不是删除已经创建的历史报价。

## 2. 配置怎么改

QtIntakeSvr 的 `config/parser-compensation.properties`：

```properties
mode=PARSER
ignoreTwoSidedQuotes=true
```

| 配置 | 含义 |
| --- | --- |
| `ignoreTwoSidedQuotes=true` | 开启过滤，**默认值** |
| `ignoreTwoSidedQuotes=false` | 关闭过滤，双边报价按原流程处理 |

沿用 `config/service.properties` 中的 `parserCompensation.reloadSeconds=10`，**默认约10秒热加载，不用重启**。前提为 `parserCompensation.enabled=true`、`mode=PARSER`。日志检索 `PARSER_POLICY`，确认 `state=APPLIED` 和开关值。

**切换后请发送新的原文测试。** 同一条消息的重试、同群副本和重启重放继续使用首次冻结的决定，关掉开关不会让之前已忽略的报价重新出现。

## 3. 被忽略的数据存在哪里

没有新增表，沿用 QtIntake 配置的数据库和 `db.schema`：

| 表或字段 | 保存内容 |
| --- | --- |
| `qt_parser_decisions.quote_text` | 报价原文 |
| `qt_parser_decisions.payload->'twoSidedFilter'->'ignoredQuotes'` | 被忽略的券、方向、价、量等要素 |
| `qt_parser_decisions.payload->'twoSidedFilter'->>'ignoredCount'` | 本次决定忽略的报价行数 |
| `qt_parser_decisions.payload->'parser'` | 原 Parser 解析候选，仍保留 |
| `qt_parser_decisions.payload->'finalQuotes'` | 过滤后保留的报价；全过滤时为 `[]` |
| `qt_parser_decisions.payload->'origin'->>'receiveId'` | 对应本次实际接收的原始报文UUID |
| `qt_received_messages.receive_id` | 原有UUID列，与审计的receiveId相等 |
| `qt_received_messages.raw_fix` | 完整原始 FIX 报文；U49文本通知不再入库 |

**被忽略的报价不会因此新增到 `quotes` 表。** 审计异步落库，稍后查询；同群多个接收副本可能有多条审计，不能把审计行数当成新建报价数。日志也会输出 `PARSER_QUOTE_FILTER state=IGNORED`，包含接收QT号、用户ID、traceId、忽略数量和要素。留痕沿用原异步队列故障策略，不阻塞报价。

## 4. 验证 SQL

将 `ficc_salestrading3` 替换为该环境的 `db.schema`。以下查询最近30分钟的过滤记录：

```sql
SELECT created_at, decision_id, receiver_qt_account,
       quote_text,
       payload->'twoSidedFilter'->>'ignoredCount' AS ignored_count,
       payload->'twoSidedFilter'->'ignoredQuotes' AS ignored_quotes,
       payload->'finalQuotes' AS retained_quotes
FROM ficc_salestrading3.qt_parser_decisions
WHERE created_at >= now() - interval '30 minutes'
  AND (payload->'twoSidedFilter'->>'ignoredCount')::integer > 0
ORDER BY created_at DESC
LIMIT 50;
```

用decision_id精确查原始报文（receive_id原有唯一索引，无新增列/索引、无历史回填、无新增启动迁移）：

```sql
SELECT d.decision_id, d.decision_key,
       r.receive_id, r.received_at, r.receiver_qt_account, r.raw_fix
FROM ficc_salestrading3.qt_parser_decisions d
LEFT JOIN ficc_salestrading3.qt_received_messages r
  ON r.receive_id = (d.payload->'origin'->>'receiveId')::uuid
WHERE d.decision_id = '替换为decision_id';
```

按decision_key查询时将WHERE改为 `d.decision_key = '替换为key'`，可能有多条审计。关联标识不参与任何业务去重；同群不同接收人关联自己的原报文。重复FIX仍可能被Inbox去重，不保证每次接收都产生新审计。

两边异步落库可能短暂查不到关联；档案关闭、队列满丢弃或数据库故障也可能缺记录。旧信封/旧审计没有receiveId，不伪造、不自动回填；已在Inbox持久化的新消息重启后保留原receiveId。

用原文关键词找原始报文：

```sql
SELECT received_at, record_id, quote_text, raw_fix
FROM ficc_salestrading3.qt_received_messages
WHERE received_at >= now() - interval '30 minutes'
  AND quote_text LIKE '%替换为测试原文关键词%'
ORDER BY received_at DESC
LIMIT 20;
```

## 5. U49文本通知

现有Parser和报价创建只处理S。所有U49通知不再写 `qt_received_messages`，也不输出常规逐条日志；不根据正文或有无价格猜测类型。S无价报价、S撤价、U29业务回执保持原流程；U49触发账号目录补齐的旁路保留。

如需临时诊断，在QtIntake日志配置中使用：

```properties
log4j.logger.ficc.qtintake.messages=DEBUG,stdout,file
log4j.logger.ficc.dps.payload=DEBUG,file
```

默认第一项为INFO，所以即使DPS正文已开启DEBUG，U49仍不打印。诊断时沿用原有正文长度上限和截断标记；DEBUG也不恢复U49入库。排查后把第一项恢复INFO。日志配置沿用现有部署/加载方式，不是Parser的10秒热加载开关。

## 6. 核心验证

选用测试环境中基础资料齐全的券，并确认 Parser 实际返回预期方向。

| 输入/操作 | 预期 |
| --- | --- |
| 开启；同一原文 A券 Bid + A券 Ofr | 忽略2条；`ignoredCount=2`、`finalQuotes=[]`，不创建报价、不回退QT |
| 开启；A券 Bid + A券 Ofr + B券 Ofr | 忽略A券2条，仅B券进入QuoteSvr |
| 热关闭，确认配置日志后发送新原文，包含同券双边 | 两边按原流程接收；热开启后另一条新原文恢复过滤 |
| 重放已过滤的同一条原文/同群副本，或重启后重放 | 不重新创建被过滤报价 |
| 两个接收人收到同群同一段报价 | 两份审计receiveId不同，分别JOIN自己的接收QT号及原FIX |
| 新消息入箱后重启再解析 | 审计仍关联重启前的原始报文 |
| U49；日志INFO/DEBUG分别接收 | 两次均不入库；INFO无逐条日志，DEBUG可见原文 |

增量脚本：`tools/verify_qt_receive_audit.py`，Python3标准库+JDK8/Maven，无C#。

```bash
python tools/verify_qt_receive_audit.py --repo . --maven /path/to/mvn --java-home /path/to/jdk8
```

追加真实本机FIX/PG验证：设置 `FICC_TEST_PG_URL`（jdbc:postgresql://127.0.0.1:端口/测试库）、`FICC_TEST_PG_USER`、`FICC_TEST_PG_PASSWORD`，再加 `--with-postgres`。需允许创建/删除临时schema，勿指向生产。脚本有堆/超时上限；默认测试Parser为替身，不冒充山证端到端。

原完整交付说明保留：[QtIntake双边过滤热修复](QA-QtIntake双边过滤热修复.md)。本版说明对应V1.10.85增量；原V1.10.84包不覆盖。
