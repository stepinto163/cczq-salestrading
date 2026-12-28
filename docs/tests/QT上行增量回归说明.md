# QT上行增量回归

## 范围与前提

本轮只测新增外发链路：持久受理、QT文本发送与ACK、山证Parser要素、发送记录查询及推送、单笔/整组文字Refer、策略版本管理。`sendQuote`保存客户端要素，`send`由真实Parser补齐；不能预先给`send`填要素绕过Parser。

环境须为PRL，测试账号有唯一STC→QT映射，收件人必须是本次获准使用的测试账号。QuoteSvr、QtIntakeSvr、CRMSvr、网关、山证Parser及其真实基础服务已启动，Quote与Qt使用相同FICC数据库/schema及`quoteSend.environment=prl`。FIX会话不可与QA另一实例同时使用。

本脚本会真实发送测试文本和Refer通知，会留下数据库、QT及审计记录，不是生产无痕测试。文字Refer的`VENUE_ACCEPTED`只表示QT接受通知，不等于原生撤销外部报价成功，不改变站内报价。

## 运行

依赖Python 3.10+和既有纯Python网关传输包`iteration1/headless-tests/cgws_ficc_tests`（`transport.py`、`gateway_wire.py`及`__init__.py`），无需C#、客户端DLL或桥接进程。账号配置使用本机已有受管测试配置，不随源码包发送密码。

```powershell
python tools/test_quote_send_incremental.py --config <本机测试配置.json> --allow-send
```

配置结构：

```json
{
  "environment": "prl",
  "gateway": {"host": "127.0.0.1", "port": 28600, "timeoutSeconds": 20},
  "account": {"username": "测试登录账号", "password": "本机填入"},
  "recipient": {"venue": "QT", "addressType": "QT_NUMBER", "address": "测试收件QT号"},
  "text": "200205.IB ofr 2.9 1000万 T+1",
  "expectedQuotes": [
    {"securityId": "200205.IB", "side": "2", "price": "2.9", "quantity": "1000", "quoteType": "1", "quantityUnit": "WAN"}
  ],
  "expectedParserQuotes": [
    {"securityId": "200205.IB", "side": "2", "price": "2.9", "quantity": "1000", "quantityUnit": "WAN", "quoteType": null, "tradeDate": null, "settlType": null}
  ]
}
```

示例仅说明格式；执行前应选当前真实基础库存在的券并确认预期。多券案例填写2至3行正文和同序预期。原文最多300字符。脚本失败即停，不自动重发外部消息。

`expectedQuotes`用于验证前端明确提供的sendQuote要素；可选`expectedParserQuotes`单独描述真实Parser原始结果。12/27实连山证生产包的该样本文本返回价量方向，但raw结果没有priceType、交易日和清算速度；本地对应预期为null，不向上游回包补字段，也不猜默认值。其他样本或版本须按实际契约填预期，不能为了通过测试删掉有意义的断言。

网关的QuoteSvr订阅配置必须包含`ficc.negotiation.report.**`。只有客户端subscribe成功、没有服务端对应订阅时，查询仍正常但收不到状态推送；配置检查入口`tools/verify_quote_send_configuration.py`已覆盖这一项。

完成一次完整实连后，重启测试QuoteSvr和QtIntakeSvr，等待日志READY及FIX连接成功，再验证恢复：

```powershell
python tools/test_quote_send_incremental.py --config <本机测试配置.json> --allow-send --verify-restart-from <已通过轮次目录> --output <新结果目录>
```

此模式核对原明细与撤价状态，只重放原requestId，不新建测试报价；同时检查持久发送记录及ACK关联。原轮次必须全部通过。

## 用例对应

每个用例的目的、输入、预期均写在脚本对应`test_...`方法内。

| 方法 | 覆盖 |
|---|---|
| test_stream_snapshot | 建流、真实订阅、固定版本页快照 |
| test_policy_lifecycle | 新建、修改、回滚、历史版本，不隐式发送 |
| test_invalid_batch_is_atomic | 第二项错误，整批零新增并指出项号/字段 |
| test_text_send_and_original_retry | 原文发送、持久受理、原requestId重试 |
| test_real_parser_and_qt_ack | 真实Parser逐笔要素、真实QT回执 |
| test_query_and_push_elements | 父查询不全展开；页成员与真实推送要素对应 |
| test_send_quote_preserves_client_elements | 前端要素不被Parser覆盖，原文不变 |
| test_single_and_group_refer | 单笔/整组范围、重叠复用、真实文字Refer回执 |
| test_expired_submission_rejected | 已过期首次请求不派发 |
| test_persisted_messages_and_physical_attempts | 可选只读查库：原文/明细ID、每条新增仅一次U41、实际ACK关联 |
| test_reopen_snapshot_and_delete_policy | 重新开流、持久状态、策略软删除及历史 |

本地结果在`.tmp/quote-send-live-*/result.json`，请求/回执/推送在同目录`evidence.jsonl`。证据含测试账号和文本，仅本地保管；对外只发汇总和必要脱敏样例。

查库核对可在测试配置增加`database`对象，提供`dsn`和`schema`，使用现有`psycopg2`依赖。连接自动设为只读、SQL超时5秒，仅查本轮消息ID。不配置时用例明确记为未验，`databaseVerified=false`，不能将该项算作数据库验收通过。

## 必须另验

纯Python结果不替代真实客户端：从当前同事客户端进入“报价管理→已发报价”，核对文本编辑、要素占位转明细、按报价分行、收件人、发送/Refer错误、翻页与断线重建。数据库核对实际发送次数、ACK关联、冻结的Refer明细、重启后原requestId与quotaId保持；不得用手工补字段使测试通过。

限流、迟到/重复/部分ACK、数据库失败及状态并发的故障注入入口是`python tools/verify_quote_send.py`。它启动隔离PG并运行组件断言，不登录QT；必须与完整服务验收分开报告。

## 只验证新增客户端页面

当前同事客户端新增 `tests/run_quote_send_desktop.py` 和 `QuoteSendDesktopChecks.cs`。仅复用旧自动化的真实网关登录、WPF页面承载方式，不迁移旧业务用例。加载当前编译的正式QuoteSendView/ViewModel和ApiManagerGatewayClient，不伪造回包，不启动其他业务页面。

在上述本机配置中增加 `desktopBaseline`（已通过实连轮次的result.json绝对路径），执行：

```powershell
python colleague_20261029/stc-client/tests/run_quote_send_desktop.py --config <本机配置.json> --output <新结果目录>
```

依赖当前客户端Release输出、Visual Studio 2022 Community编译器及现有.NET 4.7.2引用。默认核对历史实连消息的多券分行、价量缓存与WPF绑定、301字拒绝、策略保存/回滚/正文生成及测试策略清理。配置显式增加 `allowDesktopLiveSend=true` 时，向既有授权PRL收件人新增1条两券sendQuote及单笔/整组文字Refer，检查真实QT回执无刷新进入页面；不是无痕测试。子进程180秒超时停止，不运行压力测试。

12/27最新轮次16项断言通过。该测试验证正式新增页面及缓存/实际推送，不等于完整STP导航、确认弹窗人工操作或布局验收；这些剩余范围需明确保留，不能将本结果标为全客户端验收。


## V1.10.77：TBase兼容SQL与资源检查（不发送QT）

新增`tools/test_quote_send_schema_incremental.py`，使用Python标准库。源码模式检查两份SQL字节一致、13表及19条预期外键；包检查要求每个指定jar恰有一份同字节SQL，Common漏资源会直接失败，不能以QuoteSvr启动成功代替QtIntake资源检查。

```text
python tools/test_quote_send_schema_incremental.py
python tools/test_quote_send_schema_incremental.py --jar <Common.jar> --jar <QuoteSvr.jar>
python tools/test_quote_send_schema_incremental.py --ddl <本次quote-send-schema.sql> --jar <部署Common.jar> --jar <部署QuoteSvr.jar>
python tools/test_quote_send_schema_incremental.py --pg-regression
```

最后一项依赖V1.10.76已提供的`tools/verify_quote_send.py`、既有JDK17、Maven和PG二进制/依赖缓存；可用`--pg-bin`、`--maven`指定路径。只绑定本机回环临时端口，PG shared_buffers=16MB、最多12连接；构建进程有180秒时限，测试JVM沿用父POM限制，退出时停止临时PG。不连接业务库、FIX或生产，不发消息，不改真实服务配置。

5个策略/DDL用例：完整增删改查/回滚/原请求重试；权限与旧revision拒绝；新装19条即时外键及旧PG额外18保留；注入版本写入失败后父表/回执整体回滚；两个同revision修改仅一个成功。方法内写明目的、输入、预期。为构建Common，另执行既有StcUserDirectoryTest 8例；不把它计成本次新增策略用例。

结果保存在`.tmp/quote-send-schema-*/result.json`。`endToEnd=false`、`targetTBaseVerified=false`明确表示这些检查不能替代目标TBase、真实接口和客户端验证。仅源码模式通过不代表包检查或PG回归也已执行，分别看jarChecks/pgRegression。原11例实连工具和依赖未变，本包不重复发送整套。


## V1.10.78 Refer事件台账增量

- 隔离功能回归：`python tools/test_quote_send_refer_incremental.py`。仅创建本机临时PG，7项零跳过；复用V76的`tools/verify_quote_send.py`及JDK17/Maven/PG缓存。默认180秒子进程超时，测试结束停止临时PG，不登录QT。用例目的/输入/预期在同名JUnit方法中。
- 真实链路：`python tools/test_quote_send_refer_live.py --config <V76本机测试配置.json> --allow-send`。需已释放的PRL FIX、本机GW/Quote/QtIntake/基础服务和配置中的本机测试PG；复用V76的`tools/test_quote_send_incremental.py`、`iteration1/headless-tests/cgws_ficc_tests`与psycopg2。必须配置两笔expectedQuotes和测试收件人；不使用生产。实际发送1条两券正文、2条逐笔Refer，核对U29/推送/查询/PG状态链；不重复发送失败任务。单例功能验证，不是压测。
- 本包不改变SQL/接口/客户端。先合V77的资源兼容修改，再合Quote两个Java文件及测试。QA已有POM/Jenkins适配保留。Jenkins跳过PG类不等于本脚本通过。
- 回归覆盖：Refer逐笔状态/错误与父发送分离、三种迟到ACK及明确未发出失败、整组重叠和请求重试、事件写失败整事务回滚、非法批次/跨用户隔离、原发送/Parser并发与Stream兼容。失败ACK为隔离输入；本轮真实PRL验证成功链路，正式STP仅查询/查看整组。
- 结果写到`.tmp/quote-send-refer-*`和`.tmp/refer-live-*`。后者含测试业务证据，不发原始日志和凭据；不自动删除远端QT消息。本轮数据已完成文字Refer，保留追溯。


## V1.10.79：四类状态及逐笔报价生命周期

本轮仅QuoteSvr新增quotes[].quoteState：PENDING_SEND、ACTIVE、SEND_FAILED、SEND_UNKNOWN、REFER_PENDING、REFER_UNKNOWN、REFERRED。state、parseStatus（成功READY）、referState原枚举不变。由已提交发送/撤价事实统一生成；无DDL和配置升级，不新增存储列或客户端代码。

- 隔离回归：`python tools/test_quote_send_lifecycle_incremental.py`，44项，含6项新增领域生命周期、8项相关PG/流及既有领域/分页兼容。每个测试方法均有目的、输入和预期；创建临时PG，结束自动停止。JDK17、Maven及PG路径沿用V76，可用--maven/--pg-bin指定。
- 真实PRL：`python tools/test_quote_send_lifecycle_live.py --config <既有测试配置.json> --allow-send`。真实发1条两券sendQuote＋2条Refer；同请求重试和整组重叠不多发。需要QA释放测试FIX会话及本机或QA对应测试服务。脚本的只读PG核对限制localhost和明确测试schema，不能直接拿去查生产。
- 真实脚本复用V76的`test_quote_send_incremental.py`、`iteration1/headless-tests/cgws_ficc_tests`，以及V78的`test_quote_send_refer_live.py`；隔离入口复用V76的`verify_quote_send.py`。无C#依赖；既有psycopg2用于只读核对，账号/配置沿用既有测试环境，不随包发送。
- 已存READY记录经真实get核对；没有既存READY时脚本明确返回historicalParser.verified=false，不把它当本轮新Parser解析验收。真实拒绝/部分受理/未知恢复在隔离用例覆盖，实连不伪造上游ACK。
- 前端新增可选明细字段quoteState即可；查询get、view.open/query、report均提供，父消息send.query不展开明细。旧客户端无需改动即可继续工作；正式STP已查看新字段原始详情，本轮未加生命周期列表列。
- 本机另做真实QuoteSvr重启后的只读核查：原两笔仍REFERRED；不重发QT。真实端到端和隔离测试结果分开登记，不将后者当作真实失败ACK验证。

## V1.10.80：两层业务状态及Refer兼容

本轮更新V79两份Python入口，不增加全集依赖。

```text
python tools/test_quote_send_lifecycle_incremental.py
python tools/test_quote_send_lifecycle_live.py --config <既有V76测试配置> --allow-send
```

隔离脚本47项：新增零报价文本、旧执行事实恢复、不同消息隔离，保留发送/Refer各终态、解析、事务回滚、分页/推送和错误留痕；Refer受理应答核对quoteState及旧referState。各用例有目的/输入/预期。依赖仍为V76 verify_quote_send.py、既有JDK17/Maven/PG。

实连脚本复用V76 Suite/纯Python传输及V78 test_quote_send_refer_live.py；仍只发1条两券、2条Refer，明确PRL且确认会话可用后运行，不连生产。新客户端逻辑用quoteState等待结果，同时检查旧字段兼容；既存READY记录只读验证，不冒充本轮Parser解析。正式STP详情、实际进程重启另行核对，不将组件结果称为完整端到端。

本机47增量、127较广回归及真实PRL/正式STP/Quote重启通过。实际失败/迟到ACK只隔离覆盖，目标TBase和新Parser请求未验。详见quote-send-two-level-state-20261228.json。
