# V1.10.69：群Parser采用决定、sent归档及历史诊断

前序交付V1.10.68（仅R3工具）；本次QtIntake、QuoteSvr完整组件源码及增量Python。不是全系统累计发布；不含客户端、Parser、Cal、CRM、FiccBase或Notification源码更新，不部署生产。

## 修改目的

- 同群接收副本共享首次Parser采用决定，避免一份超时回退QT、另一份采用Parser而形成两套报价。各接收人原报文、来源、路由和审计仍独立，QT拆券回退不漏券。
- `inbox/sent`默认保留7天，后台压缩到`sent-archive`并保留重放保障；每60秒、每批500份。归档不自动删除，仍会增长。
- 历史查询追加`HISTORY_DIAGNOSTIC`分段计时，区分候选准备、参数绑定、连接池、SQL、解码和投影。未擅自改SQL、索引或筛选含义；生产慢查根因待实际日志定位。

## 合并和配置

- 主目录main为来源，组件前序代码：QtIntake `88ddd0c2`（V67），Quote `1ab5b2b6`（V66）。V68无服务变更。包内增量补丁从集成基线`0028ecd6`生成；完整组件源码包含已交付V65改价、V66收益率口径、V67回显过滤，请勿回退这些修复。
- Common/API沿用V66或已合其更新的更新版本，未重复交付；JDK8、既有STC依赖及原版山证Parser/Cal继续沿用。父POM随包供核对，不覆盖QA较新公共依赖。
- 无DDL、无前端协议变动。只改QtIntake配置与Salt模板，部署自动生成四项`inbox.sentArchive.*`；源码本机启动也已提供。详细键值见[设计/使用说明](reviews/Qt群解析采用决策-sent归档-历史诊断-20261223.md)。
- 如QA已有更新或冲突，以QA当前源码为合并起点，逐项合入本补丁，不用整个目录覆盖；冲突回传具体文件再核对。最后已知QA回邮仍是Qt V65，不能把本邮件发送当作已合并部署。

## 已完成与未完成验证

69项定向Qt回归、16项增量Java/真实PG测试（Python驱动）、3项Python自测通过。另完成本机真实FIX→原版山证Parser→Quote/Cal→网关/PG，真实3秒超时+迟到+群副本、单聊、18份归档/重放/恢复、真实QT PRL两券发布和非空历史查询；详见[实际证据摘要](test-results/qt-maintenance-20261223.json)。

桌面客户端缓存/页面未验；生产历史大数据量性能未验。完整Qt测试曾因30秒fork上限整体失败（无断言失败、27项未配置PG而跳过），不宣称全套通过。此包为后端已测候选，不标记整体验收通过。

## 增量Python与回滚

随包`tools/verify_qt_group_archive_history.py`，无C#。每个用例就地注明目的/输入/预期；`selftest`验证工具，`components`驱动本次16项源码测试，`archive`只读校验运行档案，`logs`校验指定历史请求日志。这些命令不冒充桌面或真实FIX端到端验证。

```bash
python3 tools/verify_qt_group_archive_history.py selftest
python3 tools/verify_qt_group_archive_history.py components --repo . --maven /path/to/mvn --java-home /path/to/jdk8
python3 tools/verify_qt_group_archive_history.py archive --inbox /path/to/data/inbox
python3 tools/verify_qt_group_archive_history.py logs --file QuoteSvr.log --request-id REQUEST_ID
```

组件测试需要已有Maven/Common/STC依赖；PG测试只连接本机隔离库，用`FICC_TEST_PG_URL/USER/PASSWORD`指定既有测试连接。未配置导致跳过会使脚本失败，不报假通过；不会写DM/IBOR。本次无新增共享Python依赖，不重发整套测试集。

旧QtIntake只认识明文，**压缩后回滚旧版前必须停服恢复**，并留足解压空间：

```bash
python3 tools/verify_qt_group_archive_history.py restore --inbox /path/to/data/inbox
```

工具检查Inbox独占锁，已存在且相同的明文不重复写；冲突报错，gzip保留。本机实际18份恢复通过。正常运行无需执行restore。
