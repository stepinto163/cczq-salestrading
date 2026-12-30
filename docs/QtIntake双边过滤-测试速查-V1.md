# QtIntake 双边报价过滤：测试速查

适用版本：**V1.10.84**。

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
| `qt_received_messages.raw_fix` | 收到的完整原始 FIX 报文，仍按原接收档案机制保存 |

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

用原文关键词找原始报文：

```sql
SELECT received_at, record_id, quote_text, raw_fix
FROM ficc_salestrading3.qt_received_messages
WHERE received_at >= now() - interval '30 minutes'
  AND quote_text LIKE '%替换为测试原文关键词%'
ORDER BY received_at DESC
LIMIT 20;
```

## 5. 最少测这四项

选用测试环境中基础资料齐全的券，并确认 Parser 实际返回预期方向。

| 输入/操作 | 预期 |
| --- | --- |
| 开启；同一原文 A券 Bid + A券 Ofr | 忽略2条；`ignoredCount=2`、`finalQuotes=[]`，不创建报价、不回退QT |
| 开启；A券 Bid + A券 Ofr + B券 Ofr | 忽略A券2条，仅B券进入QuoteSvr |
| 热关闭，确认配置日志后发送新原文，包含同券双边 | 两边按原流程接收；热开启后另一条新原文恢复过滤 |
| 重放已过滤的同一条原文/同群副本，或重启后重放 | 不重新创建被过滤报价 |

原完整交付说明保留：[QtIntake双边过滤热修复](QA-QtIntake双边过滤热修复.md)。本页仅整理配置与验证方法，不修改代码或原交付包。
