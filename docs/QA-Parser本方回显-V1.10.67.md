# V1.10.67：本方回显不得重新进入Parser

状态：本机77项回归通过，含真实回环FIX和隔离PG；实际QA Parser/Quote/客户端全链路未验，PARTIAL候选，不代表已获生产验收。

## 修改与基线

用户确认本方消息直接忽略，不再讨论扩大接收范围。本包只在QtParserCompensationStage.wrap增加N/H业务准入检查：沿用Mapper的SELF_SENT_QUOTE判定，返回原入口记录忽略，不调用Parser、不派生、不创建报价。缺chatType也一样处理。原始接收日志/结构化记录继续保留。

对手合法无价/缺字段报价仍可补偿；Z继续既有待确认，不自动Refer；文本REF及Parser失败回退、模式热切换不变。没有改群路由键、归属、标题分类、协议、配置或数据库。对仅有本方回显的消息恢复原QT规则，不自动创建对手报价。

前序V1.10.66，UID1321041515，本地1ab5b2b6。QA已合Quote afff6bc，Qt仍为V65的rel_1.0.0/e85a8a9，Common257908f；本包Qt补丁适用该Qt基线，保留QA POM。仅重打QtIntake，Quote及Common不改；V66真实收益率验收仍待办。

旧版已派生入Inbox的子报价、已冻结决策及已创建报价不自动删除或重写。本次拦截新到入口，发布前请核对是否还有旧派生待发任务；有则回传数量和状态，不清库/删文件掩盖重复，也不把旧任务产出当作新入口失效。

## 增量Python

tools/parser_compensation/verify_self_echo.py：独立Python3标准库，无C#。新增Java用例逐项有目的、输入、预期注释。脚本执行指定测试集合并核对本次JUnit报告；拒绝失败、跳过和旧报告冒充通过，240秒父进程看门狗。

```bash
python3 tools/parser_compensation/verify_self_echo.py --components /path/to/ficc --settings /path/to/project-settings.xml --output echo-result.json
```

需Java8/Maven及正常项目依赖；可指定--maven、--java-home、--pom-name。默认走正常Maven依赖解析，不写死离线模式；依赖及仓库ID均已就绪才使用--offline，也支持既有MAVEN_ARGS。默认61项，含127.0.0.1临时FIX会话（Parser/Quote替身），不连接外部FIX。

可另加--with-pg执行16项QtGroupRoutingTest（参数展开后），共77项。仅允许本机独立PG，须设置FICC_TEST_PG_URL、FICC_TEST_PG_USER、FICC_TEST_PG_PASSWORD，账号需能创建和清理独立测试schema；不能指向QA业务库或生产库。脚本不自动启动PG。

## 本机验证

- Python实际运行77项，0失败/0错误/0跳过；覆盖QT/PARSER的本方N/H、有/无chatType、非法操作方校验、对手无价与缺方向补偿、Z待确认、模式热切换、重放及群路由。
- 真实本机FIX会话连续发送本方N/H和随后对手消息，只有对手进入Parser、派生及转发，FIX保持连接；外部Parser与Quote是替身，不能称完整服务验收。
- QA09:59六份原FIX原值离线送入实际wrap：2份本方被忽略、4份对手符合补偿准入；此检查未启动Parser/转发，不把它计为6项端到端。
- Java测试堆512MB，独立父进程看门狗；无负载测试。真实PG测试schema清理为0，进程停止；未占QA或生产FIX。
- 首轮新夹具缺测试登录配置、异常/返回状态预期错误已纠正；第一次无PG报告13个方法跳过不计通过，完整重跑才得77通过。没有修改产品来绕过测试。

## QA验收

在PARSER模式重新发送原“标题+Bid+Ofr”群消息，保留三接收方日志：本方18035=1必须有SELF_SENT_QUOTE，无对应Parser派生/create；另两位对手副本经既有群去重只形成一套。**本轮标题未修，该原样本预期从6笔降为3笔，不是2笔。** 另用无标题Bid/Ofr验证只创建2笔，并核对实际客户端数量、归属。

再验证：本方H回显也忽略；对手合法无价、缺方向可解析；Z/文本REF仍待确认、不自动撤价；模式切回QT行为一致。保持原始字段，关联receiptId/decisionId/requestId/quoteId，不能手补chatType或删除历史记录制造通过。

请回传合并提交、构建/部署版本、Python结果、真实FIX/Parser/Quote输出及客户端证据；未做部分明确列出。标题方案、V65真正改价来源标识与旧改价脚本events适配仍单列待办，本包不声称这些已完成。
