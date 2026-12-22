# V1.10.65：Parser模式改价关联修复（候选）

## 修复效果

原先每条新消息生成新Parser子编号，改价也生成新待确认报价。本轮分开“事件幂等编号”和“报价更新关联键”：

- 新事件仍有独立requestId/clientQuoteId；重复事件沿用冻结编号，原幂等规则不变。
- 优先用有效QT协商号18033；没有时用有效原报价号117。再按群/聊天类型/发送方、最终归属人、接收账号、券和方向隔离。
- 同来源同券同方向唯一待确认：2.5→2.6，仍是同一个quoteId，revision加1；原clientQuoteId不被新编号替换，新来源编号保存在source。
- 已确认ACTIVE不自动改价，新价仍生成待确认；未授权自动撤价，本轮不改Refer。
- 同券同方向多笔、已有多个待确认候选、缺少可靠来源号：不猜测覆盖，保留独立待确认行为。不会自动清理之前已产生的重复记录。

Qt日志`PARSER_DERIVED updateLink=SOURCE`表示可按稳定来源关联；`CHILD_ONLY`表示保留逐笔独立键。Quote响应的quoteId/revision及报价私有推送用于核对最终效果，SOURCE不意味着必然有旧报价可更新。

## 实现及兼容

Common新增ParserQuoteLink纯内存编码工具；Qt在决策档案中冻结parserQuoteKeys；Quote维护待确认来源内存索引，随恢复/更新/确认/删除清理。按现有OMS同券队列处理，关联依赖别名与旧记录一致，无新表、无热路径数据库查询、无新增全局业务锁。既有流程中的I/O技术债不属于本轮整改，不声称整个链路已无I/O。

旧决策没有parserQuoteKeys时仍生成原CHILD请求，避免升级重放内容冲突。新事件可找到唯一的旧CHILD待确认记录；不改历史请求或已冻结档案。券/方向改变不视为对原行改价；新旧来源标识不一致时不强行关联。

接口字段不增不删，前端不改；已有source.parserQuoteKey的内部取值变化。Qt报价方、群路由、群消息去重、缓存及全量Parser失败回退规则保持原状。

## 合并与部署

- 前序V1.10.64：主目录main产品基线f0e1509c；本包为此基线之后Common、Quote、Qt的增量。QA对应Common原版、Quote rel_1.1.0/515ad72、Qt rel_1.0.0/ce01580；保留QA的990fdec测试POM改动。
- 先构建/install Common，重新打包Quote与Qt并核对各包中的Common；先部署Quote，再部署Qt。Notification/前端无改动，不要求重发其他服务。
- 无新配置、无DDL。确认QA部署后`parser-compensation.properties`仍为期望模式；模板默认QT，不应误以为PARSER已启用。
- 回退注意：旧Qt二进制不认识新冻结关联键，不能直接用旧Stage重放V65新决策。保留Inbox及决策档案，需用兼容版本处理这些记录；切QT只影响新接收，不清空待处理数据。
- 附修正V63的Python校验：ComponentLog实际成功状态为INITIALIZED，不是READY。只修测试断言，不改产品启动日志或超时配置。

## 增量Python运行

Python3标准库，无C#。三组件源码测试需要Java8、Maven及已有STC/Maven依赖；先设置FICC_TEST_PG_URL、FICC_TEST_PG_USER、FICC_TEST_PG_PASSWORD指向本机隔离PG，禁止指生产。测试自动新建/删除独立schema，不修改业务表；不连QA/生产FIX，本机FIX测试只使用127.0.0.1。QA保留512MB/180秒测试POM；脚本逐进程240秒看门狗。

```bash
python3 tools/parser_compensation/verify_repricing.py --self-test
python3 tools/parser_compensation/verify_repricing.py --components /path/to/ficc --maven mvn --java-home /path/to/jdk8 --output reprice-component.json
```

QA若使用分组件仓库，按脚本SUITES清单分别执行Maven测试即可；或者在一个临时目录的iteration1下链接三个工程。Common先install，随后Qt和Quote test。脚本每类测试必须产生新报告，跳过也判失败，不接受历史报告充数。每项Java用例、Python校验均含目的/输入/期望注释。

真实接口场景：同一QT会话发送一笔、修改价格后再发送；重复重放第二事件。保留本次Qt与Quote完整DPS请求、回执和私有报价推送，合为UTF8日志（不要混入无关截断大行情）。

```bash
python3 tools/parser_compensation/verify_repricing.py --log qa-reprice.log --first-request PARSER-FIRST --next-request PARSER-NEXT --output reprice-live.json
```

若直接重放Quote内部create请求，可增加`--require-replay`要求第二事件有重复回执；重复FIX通常已在Qt去重，不应要求再次调用Quote。

此日志模式检查稳定键、同quoteId、revision只增加一次、最新价格与来源的待确认推送，不代替客户端缓存/页面核验。升级前CHILD→新稳定键的迁移另由组件用例及QA专项场景验证，日志模式上述命令用于两次新版本事件。

## QA待验

1. 真实QT→生产版本Parser→Qt→Quote→客户端：同来源改价仍同quoteId，列表原行更新、价格/报量正确，无多余待确认；重复重放不多加版本。
2. 多券、Bid/Ofr、多档/歧义、群多人副本、改价后人工确认；已确认原报价不被新提案覆盖。
3. 有效117无18033；缺少两种有效来源号不误合；旧冻结决策重启重放无冲突。
4. V62/V64真实Parser/群三副本/页面原待验项继续保留；V63虽QA正常启动，但尚未验证大于8秒恢复场景。

本包是PARTIAL候选，不是已完成端到端验收的生产版本；实际本机测试结果见docs/test-results/parser-repricing-20261222.json。未连接生产FIX、未压测、未部署生产。
