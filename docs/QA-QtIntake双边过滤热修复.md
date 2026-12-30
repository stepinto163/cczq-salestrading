# QtIntake：忽略 Parser 同券双边报价

基于 12 月 25 日生产代码（`9653fc1e`）修改，只涉及 QtIntake。QT 上行功能保留在 `qt-uplink`，不随本次热修复合入。

## 行为与配置

在一次成功采用的 Parser 结果中，同一完整券码同时存在 Bid（1）和 Ofr（2），忽略该券的全部报价行；其他券按原流程处理。例如 A券 Bid、A券 Ofr、B券 Ofr，只转发 B券 Ofr。

`config/parser-compensation.properties`：

```properties
ignoreTwoSidedQuotes=true
```

默认开启。设为 `false` 关闭，沿用现有 `parserCompensation.reloadSeconds=10` 后台热加载，不需要重启。配置值只能为 true/false；加载失败保留上次有效配置。源码配置与 Salt/Jenkins 模板已同时补齐，部署参数为 `parserIgnoreTwoSidedQuotes`。

- 仅处理成功采用的 Parser 报价结果；QT模式、Parser失败或不完整时的整条QT回退、撤价待确认规则不变。
- 同券多档双边全部忽略；不同市场视为不同券；不跨原文、账号或时间累计双边判断。
- 全部被过滤时结束该条处理，不能因为结果为空而重新回退QT。
- 开关由新收到的消息捕获。同群共享已冻结决定、未完成重试和重启重放继续沿用原决定，防止切换后重复创建。升级前已入箱的旧信封保持原规则；不是追溯清理已接收或已创建报价。
- Parser缓存保留原始候选；过滤只作用于本次决定，不污染缓存或改变现有身份、路由和幂等键。

## 留痕

不新建表。沿用现有异步审计，`qt_parser_decisions.payload` 保留原Parser结果、最终保留结果和 `twoSidedFilter`：

```json
{
  "enabled": true,
  "reason": "SAME_SECURITY_BID_AND_OFR",
  "ignoredCount": 2,
  "ignoredQuotes": [
    {"securityId": "200205.IB", "side": "1", "price": "2.9123", "quantity": "1000"},
    {"securityId": "200205.IB", "side": "2", "price": "2.9124", "quantity": "2000"}
  ]
}
```

日志检索 `PARSER_QUOTE_FILTER state=IGNORED`，包含实际接收QT号、内部userId、traceId/receiptId、决定编号、被忽略要素和保留数量。首次冻结决定时记录，重放不重复展开该警告。配置加载日志检索 `PARSER_POLICY`，其 `state=APPLIED` 记录包含开关值。

```sql
SELECT decision_id, payload->>'text' AS original_text,
       payload->'twoSidedFilter' AS ignored_quotes,
       payload->'finalQuotes' AS retained_quotes
FROM ficc_salestrading3.qt_parser_decisions
WHERE (payload->'twoSidedFilter'->>'ignoredCount')::integer > 0;
```

schema按实际环境替换；沿用现有审计故障策略，不因诊断库故障阻塞报价。

## 增量回归

仓库根目录执行，依赖 Python 3 标准库、JDK 8、Maven及原工程依赖缓存，无 C#：

```powershell
python tools/verify_qt_parser_two_sided.py --repo . --maven iteration1/runtime/tools/apache-maven-3.9.16/bin/mvn.cmd --java-home iteration1/runtime/tools/jdk8/jdk8u504-b01
```

94项组件回归通过：默认开/关、配置非法保留旧值、实际定时热加载、混合券与多档、全过滤不回退、缓存不污染、同群副本、重启/重放、捕获配置、既有QT回退/撤价/路由/账号缺映射规则及打包配置。每个新增测试代码内注明目的、输入和期望。

真实山证Parser及网关/落库验证状态以 `docs/test-results/qt-parser-two-sided-20261230.json` 为准。组件通过不等于正式客户端、外部QT或生产验收通过。
