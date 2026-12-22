# QuoteSvr数据库超时配置 V1.10.63

生产12月21日18:04启动读取报价被8秒SQL预算取消；18:16调整后因socket预算未大于两个SQL预算，在连接数据库前校验失败。本次仅修改QuoteSvr配置，前后端协议与业务规则不变。

## 修改与合并

前序交付V1.10.62（163 UID1321041505）；该包仅Qt，QuoteSvr沿用V1.10.61（QA rel_1.1.0/05111a3）。本包是最新main的两份Quote配置增量，不整工程覆盖，不改Common默认值、SQL或其他服务。保留QA自己的较新配置；合并以下参数到源码config/service.properties和salt-formula/cgws-ficc-saletrading-quotesvr/files/config/service.properties：

```properties
db.statementTimeoutSeconds=30
db.recoveryStatementTimeoutSeconds=30
db.socketTimeoutSeconds=45
```

单位均为秒。Jenkins沿现有Salt模板自动生成部署配置，无新增模板变量、无手工example步骤。adapters.properties后加载，同名项需保持一致；以启动日志打印的实际配置路径为准。共享DBPool只提供数据源连接信息，本次不修改DBPoolConfig.ini。

启动workingQuotes当前仍走普通查询，因此普通预算也需提高。该预算影响采用此配置的JdbcStore查询，不只是启动；独立历史查询池硬编码的8秒不随本包改变。恢复预算预留30秒，socket45秒严格大于两个预算。本包是解除8秒启动限制，不能宣称SQL性能问题已解决。

## 增量Python及实际验证

Python3标准库，无第三方依赖、无账号；只读本地配置和日志。包内脚本每个检查均写明目的、输入及期望。

在QuoteSvr工程目录检查源码和模板：

```bash
python3 /path/to/verify_quote_db_timeouts.py --config-dir config --config-dir salt-formula/cgws-ficc-saletrading-quotesvr/files/config
```

Jenkins打包后及QA实际启动后，在运行目录执行：

```bash
python3 /path/to/verify_quote_db_timeouts.py --config-dir config --startup-log /path/to/current-startup.log --output timeout-check.json
```

日志应来自单实例本次启动，包含DATABASE STARTING至QUOTE_SERVICE INITIALIZED。脚本拒绝缺失起点、组件FAILED、尚未INITIALIZED。组件INITIALIZED不等于端到端通过，必须再用既有客户端/真实接口验证登录、当日报价查询与一次正常业务操作并按原流程清理测试数据。请回传实际三个配置值、启动耗时、回归结果和合并提交。

本机源码和模板4项静态检查通过，diff检查通过；未跑Jenkins渲染、真实服务启动、生产恢复或端到端。当前环境没有Jinja2，未安装额外依赖；三项是模板字面常量，已核对无同名覆盖。QA需核对实际打包产物与服务启动，交付状态CONFIG_ONLY候选，非已验收。

若仍超时，保留该次完整异常和workingQuotes执行计划/数据库等待证据，不把重启成功当作性能修复。回退可还原本次两份文件，但会恢复8秒默认限制，不宜在事故期间盲目回退。V62 Parser修复验收仍待回邮，不被本包替代。


更正（2026-12-22，随V1.10.65）：QA UID1321041508指出ComponentLog成功状态实际为INITIALIZED。已同步修正脚本和本文，不改产品日志；此前已发送V63包保持原件，不覆盖历史交付。
