# V1.10.56：QtIntake日志精简与去重结果澄清

## 范围与合并

前序交付V1.10.55（163 UID1321041469）；QA回邮UID1321041470确认Qt rel_1.0.0/8d225bc、Jenkins#11已合并部署。此次从主目录最新main/6e9e8263开发，仅QtIntake源码/测试及增量Python；前端、报价协议、路由/去重键、报价处理和持久化顺序不变，无DDL、配置或运行依赖变化。

在已合V55的Qt组件应用`patches/QtIntakeSvr.patch`。保留QA较新的POM、部署配置和其他修复，有冲突回传核对，不能用旧完整工程覆盖。包内changed-files供逐文件核对，不是所有服务的累计源码。未改Common/Quote/CRM/Notification，不推产品远端、不部署生产。

## 日志变化

- 原始`DPS RECEIVE topic=qt.fix.*`、真实`DPS REQUEST/REPLY topic=ficc.quote.create`正文、原值、长度上限及截断标记全部保留。
- 去掉重复`FIX state=RECEIVED`，入箱结果保留`BUFFERED`并合入session、topic、原报价/协商号及接收人信息；其他入箱结果如`MEMORY_BUFFERED`、`EVENT_REPLAY`也明确区分，不将内存暂存当作落盘成功。过滤、拒绝、保存失败摘要补齐接收人。
- 合并原`FORWARD SENDING`和独立群路由结果摘要到最终`FORWARD`结果。实际调用成功是`SENT quoteCreateCalled=true`；复用成功回执是`DUPLICATE_SUPPRESSED quoteCreateCalled=false`。该布尔值表示本轮是否调用create，不表示网络超时后对端一定成功/失败。
- 同条摘要保留原接收人的`receiverQtAccount/userId/stcUsername/stcName`，另列最终`ownerUserId/ownerName/selectedAccount`；两类人员不能混为一谈。`canonicalRequestId/messageKey/rowKey/routeState`定位规范请求与去重决策。新增诊断对象仅用于日志，不进入接口或持久化数据。
- 超时保留`RETRY outcomeUncertain=true`及异常栈；隔离失败只由Forwarder输出一条`QUARANTINED`摘要，不再由Inbox重复输出同一成功归档动作。存储失败原有异常日志保留。
- 群路由周期刷新不变时不重复输出INFO；首载、实际配置变化、刷新失败/恢复仍明确记录。不改变刷新周期和配置生效逻辑。

查询实际成功调用与去重完成：

```bash
grep 'FORWARD state=SENT .*quoteCreateCalled=true' QtIntakeSvr.log
grep 'FORWARD state=DUPLICATE_SUPPRESSED .*quoteCreateCalled=false' QtIntakeSvr.log
grep -E 'FORWARD state=(RETRY|DEFERRED|REJECTED|QUARANTINED)|QT_GROUP_ROUTING state=(RELOAD_FAILED|RECOVERED)' QtIntakeSvr.log
```

需更新依赖旧`SENDING`或`QT_GROUP_ROUTING state=SELECTED`做计数的运维检索；原始DPS检索不变。前端无任何适配要求。

## 实测结果与边界

- 最终110项定向组件测试通过，无失败/跳过，包括真实本机PG路由、去重、双边、超时/恢复、单条隔离及日志专项。新增测试验证一次真实发送＋两次去重保留姓名、配置不变不刷INFO、超时和隔离不丢诊断。
- 最终16项真实FIX模拟上游→Qt→Quote/CRM/Base→GW查询通过；每个场景额外核对正文、人员、摘要条数和实际create次数。首次16项也通过；因补充异常摘要的请求关联，再用最终构建完整复核16项。共32笔待确认均经GW删除并由数据库确认DELETED，26笔保留CRM匹配信息；随后测试服务停止、隔离schema移除，DM/IBOR只读。
- 同样三份接收副本、一条单边报价：正常日志18→11条（少约39%），均含一次连接WAITING时19→12；FIX正文仍3条，create仍1次。仅单组样本，不外推整日比例或吞吐改善。
- 首轮宽范围测试未全通过：384MB测试JVM堆不足/退出超时；已存在的`StcQuoteOwnerResolverTest`仍期待映射失败抛异常阻塞队首，与既有单条隔离实现不符，本轮不修改业务迁就旧断言。新专项测试最初误写配置键，已改为实际`groupDedup.policy`，最终110项通过。不将定向结果写为全量测试通过。
- 未验实际客户端缓存/页面、外部QT/生产、HA及性能压测。仅日志调整，无前端字段改动；交付为QA回归候选，不能视为全面验收。

## 增量Python与运行

随包更新两份Python：V55的`tools/verify_qt_nickname_formats.py`新增`--verify-log-summary`及逐项目的/输入/期望注释；V53的`tools/verify_qt_group_dedup.py`兼容新旧日志计数。复用QA已用V1.10.25系列`iteration1/headless-tests/cgws_ficc_tests/transport.py`、`gateway_wire.py`；无C#、无新增第三方依赖。两份更新脚本放同一tools目录，传输文件版本/哈希见manifest。

运行前提与V55一致：独立Qt FIX会话/存储/Inbox，连接本机Python上游28689；真实Base、Quote、具备`stc.crm.resolve`的CRM和GW；私有配置含三个已有启用的QT映射、第一个对应登录账号，及allowWrites。不得改动正在使用的真实QT连接，也不得同一注册环境同时启动同名Qt服务。

QA回邮明确尚缺隔离测试环境，所以V53六例和V55十六例保持待验。请准备隔离注册/服务配置后运行，不能拿只读探测代替本轮写入链路验收；既有真实CRM与用户映射可复用，无需为测试造机构/联系人或手填CRM ID。

先启动Python，看到`FIX_FEED_READY`后启动独立QtIntake。日志参数必须指向有DPS正文的**主日志**，不能用仅INFO控制台文件；Qt的`ficc.dps.payload`按现有配置启用DEBUG。每次新建模拟FIX序号存储目录。

```bash
python3 tools/verify_qt_nickname_formats.py \
  --config /path/to/qa.private.json \
  --suite-dir /path/to/headless-tests \
  --inbox /path/to/isolated-QtIntake/data/inbox \
  --intake-log /path/to/log/QtIntakeSvr_20261216.log \
  --account observer --bond 240210.IB --institution 国信证券 \
  --report qt-log-summary-result.json --allow-qa-writes --verify-log-summary
```

脚本仍为16个典型场景，逐场景检查日志契约和真实查询结果；结束删除本轮报价并get确认DELETED，审计记录保留。不是无痕生产测试。故障时先检查cleanupComplete及结果，不盲目重复运行。请回传合并提交、部署版本、16例结果与日志摘要；201昵称原始数据双方尚未取得，继续登记为未验，不能承诺样本匹配率。
