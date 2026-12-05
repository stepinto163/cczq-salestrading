# V1.10.22：QT群路由迁移、人员日志及DBPoolConfig引用核对

本包为QA回归候选，前序统一交付V1.10.21（163 UID1321041349）。先审查合并QA邮件UID1321041350四服务最新源码，再叠加本轮改动。包括QtIntake、Common、QuoteSvr、CRM配置的增量补丁及增量Python。未完成外部QT至同事客户端的完整端到端验收，不作为已验收生产版本。

## 实际变化

1. QtIntake收到FIX后，从启动加载、后台刷新的STC用户目录识别原始接收人，日志记录userId、stcUsername、stcName以及QT账号。未找到唯一有效映射时明确记录原因，不伪造用户名，也不把路由后的处理人写成原接收人。
2. 新群消息路由迁移到QtIntake，使用原FICC库同一schema中的qt_group_routes及qt_group_deliveries。匹配次序、QT_GROUP_V1帖子/报价行指纹保持原规则；单聊不走群路由。不会把跨群冲突优化夹带进来。
3. create请求intake中保留ownerUserId，新增可选ownerName（STC姓名，空时用登录用户名）。最终处理人在发送前从内存目录补齐，Qt发送日志、请求正文和Quote接收摘要都可看到。名称不参与鉴权、归属、报价数据或请求幂等指纹，不扩大前端消息。
4. 内部增加routingPolicy="QT_GROUP_V1"，表示接入端已路由。Quote验证服务凭据后跳过二次群路由，保留原报价校验、CRM、业务去重及请求幂等。旧协议没有该标记，仍保留旧路由兼容路径，便于分批升级；没有删除Quote旧路由类或旧表。
5. 原始请求继续保留在收件箱。首次规范请求在独立后台线程保存，成功后转发，确保请求号和归属不因超时或重启改变。转发线程最多等待本轮保存250ms；未就绪保留并延后本条，FIX继续接收，后续可处理消息继续推进。数据库调用不持FIX接收锁或Quote共享锁。
6. 新决定不另外持久化Quote的成功回执；重复投递复用同一规范请求，由Quote原有幂等机制处理，避免Quote异步落库尚未完成时，Qt独立的成功回执掩盖重启恢复。原表中已存在的旧回执兼容读取。
7. 路由库暂不可用时，路由状态NOT_READY，后台自动重试，不能因此停止FIX；恢复后READY并继续处理收件箱。状态接口新增groupRoutingReady。STC目录/群规则正常刷新间隔60秒，可配置；匹配过程不逐条查询STC用户表。发布报价的原身份校验不改。

请求变化仅在服务接入字段：

```json
{
  "intake": {
    "ownerUserId": "原有STC用户ID",
    "ownerName": "最终处理人姓名",
    "routingPolicy": "QT_GROUP_V1"
  }
}
```

以上是字段片段，不是可直接发送的完整请求。原sourceUserId、sourceTime、externalMessageId及quotes等字段保留；群规范请求内sourceUserId仍沿用旧实现的最终QT处理账号，原始接收人保留在入箱原件、receivedAccount和FIX/转发日志。前端无需修改。

## 数据库和配置

- QtIntake新增对FICC库上述两张表的SELECT/INSERT/UPDATE，沿用Quote的FICC_SALESTRADING连接及db.schema；不读写quotes/history，不写STC、DM或IBOR，不复制另一套路由表。
- 启动前原Quote建表流程须已完成；本包不创建另一个schema。Quote原表和Qt收件箱/旧group-decisions目录均保留。
- groupDedup.policy改为INTAKE_ROUTING_V1；源码与Salt模板同时更新。Jenkins参数databaseSchema必须与该环境Quote一致，不能把本机/QA默认值覆盖到其他环境。共享连接文件仍由既有部署流程管理。
- 用户要求所有服务统一DBPoolConfig.ini。更正合并前检查：本次QA回邮四组件确实仍有SalesDBConfig.ini；本包相对QA回邮统一恢复DBPoolConfig.ini，包含Common默认值、启动脚本/Jenkins及配置引用。现有七服务本机配置20处核对通过，含CRM新增部署配置。Qt打包路径统一为`${env:ATS_ROOT}/control/DBPoolConfig.ini`。本机Parser是旧基线，不能代表QA新山西Parser的实际配置；请对QA所有服务源码/模板和部署目录运行随包检查/修正脚本，现有连接内容不变。
- 若QA现场曾自行改名，随包脚本可核查/恢复引用；不改连接地址、账号、密码、源名称。其他配置冲突以QA实际环境为准，但本次要求的文件名统一为DBPoolConfig.ini。未直接修改生产环境。

## 合并及部署顺序

四组件补丁分别基于QA邮件UID1321041350的原始快照：CRM 8ddc8c823、QtIntake e0faa013c、Quote dfff81203、Common 8689942da。本包包含该QA基线尚未合入的V1.10.21接入修复，不要重复叠加V1.10.21原补丁。先合并Common、Quote、Qt及CRM配置补丁，分别在组件根目录执行git apply --check，再应用；changed文件供复核。Common先构建安装，Quote和Qt必须带配套Common，不能混放0.1.0/0.1.1或残留旧快照Jar。Qt启动检查ownerName/routingPolicy字段，版本错配明确失败。

先部署兼容新字段的Quote，再部署Qt并启用INTAKE_ROUTING_V1。保留旧收件箱和路由表，禁止清空重建。不要同时保留新旧主动路由处理进程；双机接管尚待QA回归，不能当作已经验证。回退Qt时使用原SERVER_ROUTING_V1及对应旧二进制，保留兼容Quote和数据。

## 增量Python及运行方式

依赖沿用既有基线：Python3.9+标准库，Java8/Maven及项目仓库；真实接口复用V1.10.4及后续已发ficc_console.py，配置与V1.10.21的gateway/accounts.trader/allowWrites=true、QtIntakeSvrAuth.properties相同。没有C#桥接或新增Python依赖。凭据使用环境已有配置，不随包提供。

```bash
# 组件回归：PG仅使用本机隔离库，沿用FICC_TEST_PG_URL/USER/PASSWORD三个测试环境变量。
python3 verify_qt_routing_owner.py --component common --project /path/common --maven mvn --java-home /path/jdk8 --report common.json
python3 verify_qt_routing_owner.py --component quote --project /path/quotesvr --maven mvn --java-home /path/jdk8 --report quote.json
python3 verify_qt_routing_owner.py --component qt --project /path/qtintakesvr --maven mvn --java-home /path/jdk8 --report qt.json

# 单用户真实接口：隔离测试环境，使用实际存在的券，测试后删除所建草稿。
python3 verify_qt_owner_interface.py --config /path/test.local.json --gateway-script /path/ficc_console.py --intake-auth-file /path/QtIntakeSvrAuth.properties --quote-service QuoteSvr --security 250220.IB --report owner-live.json

# 核对源码或已部署服务；--root可重复传入各服务目录。
python3 verify_dbpool_config_name.py --root /path/ats_root/stc --report dbpool.json
# 仅QA现场存在另名引用时使用；先保存.before-dbpool备份，仅替换文件名。
python3 verify_dbpool_config_name.py --root /path/ats_root/stc --fix --report dbpool-fixed.json
```

组件脚本180秒进程看门狗；接口脚本90秒。PG测试建立/清理随机schema，只允许本机连接，未设置PG不能把跳过当通过；远端QA库可按既有方式映射本机端口，但只能指向专用测试库。接口脚本只测试协议和真实Quote行为，不能冒充从外部QT取得姓名的端到端测试。

## 已验证与待验

- QA合并后Common协议/筛选适配共19项、Quote 43项、Qt 31项通过；其中Quote包含14项原识别转换测试。Qt包含真实TCP FIX回环，但下游为替身；群决定存储使用真实隔离PG。覆盖原接收人与处理人不同、姓名缺省、改名重放、重复群行、双边、重启复用、映射恢复、路由表故障恢复、新旧帖处理人边界及既有有序重试。
- QA合并后单用户真实GW/Login/FiccBase/CRM/Quote接口18项再次通过，3条测试报价已删除，隔离实例已停止；Quote堆3GB，有独立进程/可用内存看门狗。该测试通过直接调用接入接口验证新字段，没有假称走过外部QT。
- 未验：实际外部QT至真实Qt用户目录、Quote再到客户端缓存/页面的完整链路；生产双机切换、此次迁移的吞吐压测。没有本轮压测授权，未自动加压。请QA以原群样本回归并回传合并提交/部署版本/日志及页面结果。
- Refer按用户明确要求继续暂停；旧failed/rejected区未自动补发，跨日限制、跨群冲突、五只缺资料券、客户端新源码采用等原待办没有静默宣布完成。

源码候选已完成本机上述检查，完整端到端验收仍待QA，不得据此直接部署生产。

## QA回传合并与Parser专项边界

保留QA新增的3个BondSearch协议模型/注册（similar/regionTree/ids）、sales_trading schema兼容、Jenkins清理旧Jar和QA/PRD参数、异步日志排空后断言修正。没有修改Core实现。QA原始四份源码各自独立导入提交，来源/哈希见qa1350-merge-review-20261205.json。

用户确认QA使用山西证券ParserSvr。QuoteResource、RecognizeIntentionService及4个Common解析协议/边界文件与QA回传一致：stc.parser.bond携带userName/content/raw=true，读取扁平Code/Msg/Datas.lstQuote，再转换FICC识别预览。未调整匹配、报价、日期或清算速度规则。保留QA配置的parser.serverKey和超时。本机未取得该Parser实现，真实识别待QA，不能以14个转换测试替代。

```bash
# QA使用自己的山西Parser，无写入；需指定实际存在的银行间券。
python3 verify_parser_bridge_compatibility.py --config /path/test.local.json --gateway-script /path/ficc_console.py --quote-service QuoteSvr --parser-service ParserSvr --security 250220.IB --report parser-bridge.json
```

此脚本为本轮新增，已做Python语法/参数检查，未在山西Parser执行；检验单边、双边价量、期限/票面不当报价，并核对上游已返回日期的透传。响应形状/数值不符即失败，不会补造字段。QA请同时按原生产样本回归。

本机正式QA父POM/Core 0.1.1依赖未缓存，沿用既有0.1.0父POM/Core临时验证POM执行回归；交付pom.xml保持QA的0.1.1，不发送临时POM。QA需在既有仓库依赖下再次完整构建。本轮未验证Jenkins真实打包/部署、山西Parser、UI或生产双机，交付为明确标记的回归候选。
