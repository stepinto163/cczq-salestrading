# V1.10.18 CRM锁外匹配回归候选

## 问题与处理

生产QT报价曾为一次机构/联系人识别产生74次CRM查询，整段查询处于QuoteSvr共享锁内。普通写入的预读取还漏了复制、还原和不在内存中的历史报价；漏项会回退远程补查。

本次保留远程CRMSvr架构，不在QuoteSvr全量缓存CRM：

- QuoteSvr先在短锁内读取必要报价身份，再在锁外按ID准备CRM结果；原记录不在内存时用独立只读数据库连接读取，避免复用写事务连接。提交时仍检查权限、状态和expectedRevision。
- 锁内只使用本请求已准备的CRM记录、未命中结果或原异常。漏项明确返回未准备，不再隐式访问CRM。
- QT直聊先锁外匹配；群消息先固定并持久保存原路由/规范请求，再释放报价锁匹配。写入继续复用原requestId回执，不改变归属、去重键或版本规则。
- 前端经QuoteSvr进行的CRM列表和ID读取也移出共享锁。精确报价识别原本在锁外，保持不变。
- CRMSvr新增`stc.crm.resolve`，每次在服务内完成一个机构或联系人的唯一匹配判定，避免由QuoteSvr翻页收集。完全匹配用只读索引，未命中再做包含匹配；两个不同ID已足以证明包含歧义，无需继续扫描。

此修复不代表所有锁内I/O已移除。数据库事务、路由配置/用户目录等原审查项仍是后续任务。保留QA已做的CRM分页优先队列优化及每日08:00目录重载，新名称索引随同一目录快照重建；共享框架执行池本次不改；不可把自动识别提升当作全部CRM接口容量保证。

## 匹配规则不变

首尾去空格、大小写不敏感；机构先完整名称/简称精确匹配，没有精确候选才用包含匹配。相同ID只算一个候选；不同ID的精确或包含重名均返回歧义，不选记录。机构候选沿用原列表的简称去重，不能换成全部ID目录。联系人仅在已确定机构内匹配。未匹配、歧义继续清空相应名称/ID；CRM超时不是“未匹配”。

新内部接口示例：

```json
{"kind":"INSTITUTION","name":"华林证券"}
```

```json
{"kind":"CONTACT","name":"联系人姓名","institutionId":"实际CRM机构ID"}
```

返回`state=MATCHED|AMBIGUOUS|NO_MATCH`、`mode=EXACT|CONTAINS`；仅MATCHED返回record。沿用STC CRM扁平应答，不新增前端字段。匹配一笔机构和联系人各一次；原按ID验证另行保留，并在锁外执行。独立非STC适配器默认保留旧分页规则兼容性，正常QA/生产配置`crm.mode=stc`使用单次接口。

## 合并与部署

前序交付V1.10.17，邮箱UID1321041339已核实；Quote适用已合并V1.10.16的基线a711af67，CRMSvr和Common具体提交及补丁范围见manifest。主补丁以QA邮件UID1321041323回传源码为基线，Quote再叠加V1.10.16；已试应用。需要先合并既有修复，本包不是所有服务累计源码。

QA回传QtCounterpartyResolver尚缺V1.8.11的匹配失败清空/成功简称规则，本包该文件包含已授权的缺失规则及本次单次匹配调用，实际接口已覆盖。仅改变调用位置和服务内完成判定，不改精确/包含/歧义判定。若QA后来已补清空逻辑，按差异合并，不能重复回滚。包内changed文件为QA补丁试合并结果，Common保留QA已有similar/regionTree/ids三个接口。只需合并本次source.patch，不需要为这三个既有接口另行调整前端/Core。

先构建安装Common，再构建CRMSvr和QuoteSvr。先部署CRMSvr及其Common/handler注册配置，确认`stc.crm.resolve`真实可调用，再部署QuoteSvr及其Common。只有新版Quote配旧CRM会因缺接口失败，不允许静默回退分页。回退时先回退Quote，再回退CRM；已有CRM接口未删除。

源码control与Salt的CRMSvr/resourceCfg.ini均已注册新处理器，部署应由既有流水线生成。Quote的`crm.mode=stc`、`crm.serverKey=SERVER.CRMSvr`和3000毫秒超时沿用现有配置，ATS/GW别名不改。不得把测试私有配置、测试schema或本机端口复制到QA。配置冲突保留QA现有正确环境值，并合入新handler注册。

前端不需改动，不随包交付客户端或BondSearch Core源码。Common的新增默认方法保留独立适配器兼容性，其他服务不必为本接口同时重启。

## 增量Python回归

新增`verify_crm_outside_lock.py`，依赖已交付V1.10.4的`ficc_console.py`及既有Python3/psycopg2（复用headless依赖，不新增SDK）。连接配置沿用headless的gateway、accounts、databases.ficc；`allowWrites=true`，并发需30个独立账号及loadActors。授权文件沿用QtIntakeSvrAuth.properties，不在交付包存凭据。

```bash
python3 verify_crm_outside_lock.py --config local.json --gateway-script ficc_console.py --intake-auth-file /ATS/control/QtIntakeSvrAuth.properties --report crm-single.json
```

确认电脑/环境响应后，再单独执行：

```bash
python3 verify_crm_outside_lock.py --config local.json --gateway-script ficc_console.py --intake-auth-file /ATS/control/QtIntakeSvrAuth.properties --report crm-30.json --users 30 --approved-load
```

默认QuoteSvr/CRMSvr，可用`--quote-service`/`--crm-service`指定现有别名。默认真实券250220.IB、机构华林证券；若环境无该数据，显式更换真实样本，不补写DM/IBOR。测试会创建测试报价并通过接口删除，数据库只读核验字段和清理状态。使用隔离测试schema；90秒父进程看门狗超时即失败，超时后的测试数据需人工核对，不能报告清理成功。

## 已验证与待验

- Common178通过/1既有测试跳过；CRMSvr30通过/1既有数据库测试跳过，含102组新旧规则比较和本机/Salt注册一致性。
- QuoteSvr123项通过，无跳过（排除会连接旧远端配置的既有RequestParserTest）；真实PostgreSQL验证CRM阻塞期间独立读取、普通写入/复制/历史还原、并发版本冲突、超时后同请求恢复、直聊及群重复首次归属。
- 单用户真实登录/GW/Quote/CRM接口46请求19检查通过；最慢约52ms，6条测试报价经接口删除，真实响应四项CRM固定列和数据库逐条一致且全部DELETED。测试无外部QT/FIX接入和客户端页面操作。
- 最终30独立用户短测：630请求、450检查、零业务/清理错误；90条报价CRM固定列与响应一致且全部DELETED。创建P95 190.8ms、修改161.9ms、CRM匹配176.2ms、查询89.7ms，全部请求最慢223.4ms。单轮业务1.34秒，仅短时突发，不是持续吞吐或生产容量保证。Quote堆上限3GB，结束RSS约2.87GiB；CRM上限1GB，结束RSS约1.10GiB（RSS含堆外，非堆峰值）。
- 补充长尾30用户短测：810请求、600检查，未匹配/歧义与精确匹配混合，全部通过；创建P95 194.2ms、修改176.1ms、CRM匹配186.5ms、最慢246.0ms；120条报价字段一致并清理，单轮1.83秒。未自动提高并发数。
- 第一轮30账号在登录阶段全部5006，原因是旧压测账号已清理；该轮无业务请求、不计通过。重新创建30个专用账号后完成上述测试，并按ID/用户名/标记清理。最终单用户补测46请求、31检查、6条数据库核对通过，最慢50.4ms；初次19检查不含后来补入的数据库断言。
- QA三个组件补丁试应用及最终字节核对通过；保留QA额外三个Common接口，接口总数72→73，不能用本机70的文件覆盖。QA完整流水线未验：邮件未提供0.1.1父POM，本机离线构建失败；另用独立临时POM引用本机既有父POM，完成21项协议及CRM客户端测试，未修改交付POM。
- 外部QT/FIX、客户端缓存/页面及QA部署未验，交付为回归候选，不能标记全链路验收完成。
- 原backend工作树的ReferenceRead/ViewBuild/PriceBookService/NotificationService等未完成性能候选仍待验证，保留原文件，未混入本次隔离分支。历史期限筛选优化、QtIntake超时重试恢复、五服务HA等原待办未在本次修复中完成。

QA请回传合并提交、部署顺序/版本、新接口响应和增量测试结果，并核对真实QT群重复到达、客户端报价确认/简称显示。SMTP接受不等于QA已合并或验收。
