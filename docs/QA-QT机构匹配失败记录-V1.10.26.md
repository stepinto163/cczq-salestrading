# QT机构匹配失败记录 V1.10.26（QA回归候选）

## 范围与业务行为

用户确认：本轮先解决QT，精准报价待同事的山西Parser补充机构原名和匹配结果后接入。当前Parser的company是机构编号，空编号不证明匹配失败，不据此制造失败记录。来源列保留扩展能力，本版只写QT。

在QT机构名称被清空前记录原值及CRM真实结果：NO_MATCH（无匹配）、AMBIGUOUS（多家命中）、SERVICE_ERROR（调用CRM异常）。只记录确实尝试机构匹配的失败；没有原机构名、已有机构ID、机构已匹配而仅联系人失败，都不算机构匹配失败。本轮不改变匹配规则、报价名称清空规则、群路由、精准报价或前端协议。

一行代表一次失败匹配尝试。QT同一请求重投、再次匹配失败会新增一行，用request_id关联；后台保存同一行重试复用failure_id，数据库ON CONFLICT保证不重复插入。失败当时可能还没有本地quoteId，因此保存client_quote_id和request_id，不虚构报价编号。不存在失败记录不等于一定匹配成功，也可能未发起匹配或遇到已明确告警的记录丢弃。

## 表及查询

QuoteSvr启动时在现有db.schema自动建`crm_institution_match_failures`。只写FICC业务库，不改DM、IBOR或STC用户表。SQL随Jar和部署源码提供；正常部署不用手工复制配置或执行SQL。手工预建与重复启动兼容，已有记录不会清空。

主要字段：occurred_at（发现失败时间）、source_type、reason、match_mode、institution_name/contact_name（原值）、owner_user_id/owner_username/owner_name（最终处理人）、receiver_qt_account/receiver_user_id/receiver_username/receiver_name（原接收人）、request_id、client_quote_id、security_id、side。

context保留外部消息编号、外部报价编号、群ID/群号、原文、来源时间及操作类型；服务异常保存错误码与异常类型。字段逐项白名单采集，不保存接入令牌或异常正文。人员名称来自现有用户目录内存快照，未映射则为空，不同步查STC数据库。

以下示例的sales_trading需替换为实际db.schema；QA当前配置以其环境为准。

```sql
SELECT occurred_at, institution_name, reason, match_mode,
       receiver_username, receiver_name, owner_username, owner_name,
       security_id, request_id, context->>'chatGroupNumber' AS 群号
FROM sales_trading.crm_institution_match_failures
WHERE source_type = 'QT'
  AND occurred_at >= CURRENT_DATE
ORDER BY occurred_at DESC
LIMIT 100;
```

按source_type+时间、request_id建索引；表不加载到内存，也没有静默定期删除或历史回填。原始失败内容用于排查，暂不提供管理页面或处理状态工作流。

## 实时处理及故障策略

请求线程只构造记录副本和非阻塞入队；不新增数据库查询、同步落库、Future等待或报价全局锁。独立后台线程和独立数据库连接保存，不占用报价写连接。

用户明确选择业务优先：数据库暂时失败保留在途记录并每秒重试；内存达到上限时丢弃无法入队的诊断记录，报价照常处理。后台按计数告警，不在调用线程打印同步告警。配置已同时加入源码运行目录和Salt模板：

```properties
crmFailureAudit.queueCapacity=1024
crmFailureAudit.maximumQueuedBytes=8388608
```

容量为排队记录数，另有最多1条在途记录；字节上限覆盖两者。每个活动QuoteSvr最多增加1个写库连接。SQL超时3秒；连接/套接字默认3/5秒（如既有db.url带同名参数，遵循PG驱动URL优先规则）。连接卡住只影响本线程，主业务继续。

检索日志`CRM_MATCH_AUDIT`：RETRYING、RECOVERED、DROPPED、STOPPED、STOP_TIMEOUT。droppedTotal为本进程累计丢失，queueRejected/contextFailures区分容量/关闭拒收与构造异常。丢弃告警最多每5秒汇总一次；关闭会报告总数。正常关闭最多等待约9秒，不能排空会告警；强制退出或崩溃可能丢失尚未落库记录。这是诊断记录，不承诺故障条件下全部持久保存，不改变原报价持久化语义。

## 增量Python测试

脚本：组件目录`tools/test_crm_failure_audit.py`，Python3；数据库依赖`psycopg2-binary>=2.9,<3`。只读模式不需要客户端账号；默认不会创建报价。

```text
python tools/test_crm_failure_audit.py --schema 实际FICC模式 --request-id 实际QT请求号 --reason NO_MATCH --institution-name 原机构名
```

DSN在提示中输入（不回显），也可使用已有运行期FICC_TEST_DB_DSN。可附加`--owner-username`、`--receiver-username`核对两个人员角色。每请求最多读取最近200条记录，等待后台保存最多12秒；不从空结果推断成功。

QA接口回归模式显式加`--exercise-qt`，复用已发送V1.10.25中的`headless-tests/cgws_ficc_tests/gateway_wire.py`纯Python传输，无C#或客户端DLL。本包不重复发送未改的公共测试库。

```text
python tools/test_crm_failure_audit.py --schema 实际FICC模式 --exercise-qt --tool-dir V1.10.25的headless-tests目录 --host QA网关地址 --port 2000 --username 测试登录名 --owner-id 对应STC用户ID --receiver-qt-account 已关联QT接收账号 --security-id QA真实券码
```

按提示输入数据库DSN、测试账号密码、QA接入令牌；不要发回凭据。可提供`--known-institution`和`--ambiguous-institution`，未提供对应真实CRM样本时明确SKIP。校验：未匹配保留原名/来源、待确认报价仍成功、重复投递不重复建报价但记录两次尝试、空机构不误报，以及可选唯一/歧义场景。

该模式最多创建4条待确认报价，结束时通过既有删除接口清理仍属于测试用户且仍待确认的记录；失败清理列在pendingQuoteCleanup。诊断记录和请求回执保留，不是无痕测试，禁止用于生产。超时后需按报告requestIds核查是否还有服务端已成功但客户端未收到的报价。

## 实际验证与未验范围

- 32项Java定向组件测试通过（20匹配、4异步记录、2真实PG、6现有CRM锁边界）。最后日志分类调整后再跑24项相关测试。
- 独立本机PostgreSQL验证：自动建表、重复启动、参数化原名保存、后台同记录重试幂等、主事务不影响独立记录提交；记录表锁定时接入组件仍创建待确认报价，释放后补写。基础资料及CRM使用受控测试替身，不能称真实服务端到端。
- 增量Python只读模式实际核对上述接入组件产生的数据库记录通过，不是预先手工插入的失败行。控制台及文件均核对到初始化、丢弃、重试、恢复及关闭记录。
- 构建环境缺0.1.1父POM/Core缓存，本机沿用既有临时测试POM使用0.1.0缓存坐标；产品pom保留QA的0.1.1契约，临时POM不交付。QA需按既有Jenkins依赖重建。
- 本机GW端口28600未连通；真实GW接口模式、QT/FIX→QuoteSvr→CRMSvr→记录表、真实人员映射及客户端页面未验。没有生产连接、没有压力测试，不作为已验收版本。

## 合并部署

前序交付V1.10.25是测试工具；产品基线是V1.10.24（本地84b8567e）。QA更正邮件UID1321041367确认QuoteSvr rel_1.0.0 234b55ff已push并部署，共用Common已对齐；此状态替代09:14早先回邮。其大券集历史查询偶发8秒超时仍为独立待办，本包不声称修复。

本包仅QuoteSvr增量源码、SQL资源、运行配置/模板、测试与说明；不修改Common、Core、CRMSvr、QtIntakeSvr或客户端，尤其保留同事山西Parser交互。包含逐文件补丁及最终文件，适用基线/提交/哈希见manifest；若QA有后续改动，保留QA差异并回传，不直接覆盖。

请QA回传合并提交、Jenkins版本、实际启动`CRM_FAILURE_SCHEMA`/`CRM_FAILURE_AUDIT`日志、Python报告，并用真实QT原机构匹配失败核对来源、原名、接收人和处理人。未验事项保持待办；精准报价入口等待上游提供原机构名和真实结果后再设计接入。
