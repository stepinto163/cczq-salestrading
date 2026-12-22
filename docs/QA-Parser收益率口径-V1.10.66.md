# V1.10.66：Parser收益率缺省口径补齐

状态：本机组件及PostgreSQL回归通过；完整Parser／Cal／网关／客户端端到端未完成，PARTIAL候选，不能视为生产已验收版本。

## 修改与合并

前序交付V1.10.65（163 UID1321041510，本地c732287d）。QA回邮1511/1514确认Common 257908f、Quote 7c574e4、Qt e85a8a9已合并部署。

本包只修改QuoteSvr：Parser来源、quoteType=1且yieldType缺失时，在预算价和创建／改价之前读取本地基础资料，hasExerciseOption=true补2（行权），否则补1（到期）。与精准报价既有默认规则共用实现；明确口径保留，非法非空值仍由原校验处理。净价、全价及原QT路径不变，合法无价报价仍接收。没有资料时沿用原校验，不同步查库或回源。

原始入参不变，幂等指纹不因补全改变。历史回执按原规则重放，不批量修补旧报价。群去重、标题、来源键及撤价均未修改；不新增配置、DDL或前端字段。

在QA Quote rel_1.1.0/7c574e4上审查应用patches/QuoteSvr.patch；保留QA自身POM和环境设置。Common、Qt继续使用已部署V65，不需重发其源码。Java8、Maven及既有STC/Common依赖不变。正常流水线重打QuoteSvr并部署QA；本包没有生产部署授权。

## 增量Python脚本

tools/parser_compensation/verify_yield_basis.py：Python3标准库，无C#和新增pip依赖。每个测试方法注明目的、输入和预期。

```bash
python3 tools/parser_compensation/verify_yield_basis.py --self-test
python3 tools/parser_compensation/verify_yield_basis.py --components /path/to/ficc --output yield-components.json
```

第二条默认运行49项组件测试，需要已合入本包的Quote源码、Java8/Maven和本机已缓存的项目依赖（脚本使用Maven离线模式）。可传--maven、--java-home；QA已有测试POM可用--pom-name指定，不覆盖QA POM。

另11项创建／改价／重放／异步算价及存储测试需独立本机PostgreSQL，配置FICC_TEST_PG_URL、FICC_TEST_PG_USER、FICC_TEST_PG_PASSWORD后加--with-pg。URL只接受127.0.0.1或localhost；用户须能创建测试schema，测试自行清理。禁止指向生产或QA业务库；没有本机PG就明确未测此项。

## QA真实链路回归

1. 选资料齐全的非含权券和含权券，从QT发真实文本，确认Parser PriceTag为空，Qt发往Quote的请求确实没有yieldType，不能预先手补。预期分别补1、2；CalType分别4、7，算价成功后净价／全价正确。
2. 显式到期／行权应保留，即使与券的默认属性不同。净价、全价、无价报价不受影响。
3. 同一稳定来源改价更新原待确认报价；同一请求重放不新增报价／版本。两条独立新消息不是同来源改价证据。已确认报价保护仍有效。
4. 核对实际客户端缓存与页面收益率类型、价格和净／全价；验证算价超时或失败仍按原规则接收报价。

用QuoteSvr实际日志串联缺省请求、成功回执、真实Cal请求和READY输出：

```bash
python3 tools/parser_compensation/verify_yield_basis.py --log QuoteSvr.log --request-id 实际请求号 --basis 1 --output yield-live.json
```

本次QA原日志严格UTF-8解码通过；其他编码用--encoding指定。含权券用--basis 2。脚本支持quote.report的quotes及quote.events的events[].quote，内部事件通过不代表客户端收到。只有QtIntake日志不能替代Quote和Cal证据。日志若截断或没有完整Cal关联将明确失败，请补完整诊断日志，不改字段制造通过。

## 实际验证与待办

本机60项通过：ParserYieldBasisTest 13、QtLateQuoteTest 11、RecognizeIntentionServiceTest 14、CalSvrQuoteYieldResolverTest 22；真实本机PG已使用，外部Cal返回使用stub。Python校验器4项通过。独立测试进程512MB，未做负载测试。临时数据库已停，测试schema已清理。

QA1514原件已收到：自身FIX缺18039、Parser把标题返回为空价Ofr、PriceTag为空均可从原件核对。群和标题不在本包修改；请继续提供相关QuoteSvr原始输入／事件输出及本次修复后的客户端结果。V65改价操作如何保留来源标识仍待QT实际操作／厂商证据；V65旧verify_repricing.py的events格式兼容另列待办，本包新校验器已支持两种输出。
