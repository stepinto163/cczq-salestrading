# V1.10.30 归属人姓名统一下发（待QA验收候选）

## 需求与接口

用户要求所有页面返回归属人姓名。沿用同事FICC客户端已定义的 `ownerUserName`，不另设 `ownername` / `ownerName` 别名。本方只改后端，不附客户端源码。

| 场景 | 返回位置 |
|---|---|
| 今日报价、报价确认、报价详情、写操作结果 | 报价对象的 `ownerUserId` 同级 `ownerUserName` |
| 历史报价 | 返回历史报价对象中的 `ownerUserName` |
| 行情全部 | 逐笔报价行的 `ownerUserName` |
| 行情最优/价格簿 | `marketData.NoMDEntries[]` 中，与 `UserID` 同级的 `ownerUserName`；一本簿可有不同归属人 |
| 报价提醒 | `triggers[].quotes[]` 快照内，与 `ownerUserId` 同级的 `ownerUserName` |
| 查询分页、view.open/view.query、增量推送、行情订阅首次快照 | 以上对象在各出口使用同一姓名投影 |
| 仍保留的推荐接口/证据、来源等返回对象 | 已有 `ownerUserId` 的对象同样补姓名，不增加原本未暴露的归属人ID |

解析预览中尚未分配归属人的对象不伪造所有者；债券级聚合行不指定单一所有者。字段代表本方长城交易员，不是对手机构联系人。

姓名来源：两个服务原有 `MYSQL0` 连接所指向的 `stc_tbook_users`：优先去空白后的 `name`，空缺时使用 `username`，均无值或用户不存在时为null（序列化器可能省略空字段）。停用用户保留姓名用于历史查看。不能拿userid假装姓名，也不信任客户端提交的同名字段。

历史的报价/估值/债券资料快照保持原口径；人员姓名是当前目录显示值，不冻结历史姓名、不回写历史表。用户改名后，目录刷新成功后的下一次查询或业务推送即使用新姓名；仅改名不单独触发全量视图推送，已停留页面需刷新或等待后续业务推送。两个服务各自刷新可能短暂处于不同批次。

## 实现与兼容性

- Common新增OwnerNameProjection，对已编码的响应/推送只复制发生变化的对象分支；不会改写缓存、报价或提醒快照。新增可选DTO字段，原有字段与权限可见性不变。
- 复用现有StcUserDirectory的启动全量加载、后台刷新和不可变快照；姓名与原搜索别名/QT映射同批发布。不新增SQL、连接、配置项、数据库迁移、热路径I/O或全局锁。
- 现有 `userDirectory.reloadSeconds` 默认60秒；刷新失败保留最后成功目录，首载失败仍阻止服务就绪。
- QuoteResource普通请求、QT写入结果、普通推送和独立的订阅首次快照均处理；Notification查询/视图/推送处理。内部恢复接口不是终端页面，本轮未改变其协议，Notification在面向客户端出口补姓名。
- 同事基线 `colleague_20261029/stc-client` 的QuoteRecord、MarketDataEntry、NotificationQuoteSnapshot已有ownerUserName映射。请同事确认所有页面实际优先读取此字段；推荐页面旧本机UserNameMap调用仍需同事核对。未修改客户端，不承诺QA旧版客户端已接入。

## 合并与构建

前序已发送V1.10.29，163 UID1321041375；本包是其上的增量，必须先合并V29。源码基线fb14a641（V29产品e422b117后的记录提交），目标提交见manifest，分支codex/owner-names-20261208。

包含Common、QuoteSvr、NotificationSvr三个组件增量、对应Java测试、增量Python及说明。保留QA自己的变更：每个仓库先 `git apply --check change.patch` 再合并。先构建Common 0.1.1-SNAPSHOT，再重新构建部署Quote/Notification；确认发布目录没有旧Common重复jar。无前端、Parser、BaseSvr、QtIntake、Core或环境配置变更。本包不替代其余组件历史交付。

已知独立问题继续保留：QA回邮UID1371确认V26构建jar缺 `004-crm-institution-match-failures.sql`，当时仅补运行jar。请新包验证SQL资源和CRM_FAILURE_SCHEMA启动，不能假定本次姓名修改已修复其打包问题。QA V27/V28功能用例的既有失败/阻塞也不在本次修改范围，台账继续跟进。

## 实际验证与边界

- 38项Java组件/隔离PostgreSQL回归通过，0失败0跳过；包括目录优先级/缺失/停用/刷新失败/数据库刷新阻塞时内存读取、今日/未确认/历史、行情全部/最优、改名后分页、提醒查询/视图、两服务资源发布和行情订阅首次快照。检查返回姓名不改写报价缓存及历史存储。
- 6项Python校验函数自测通过。小型组件夹具不是QA真实用户与债券资料，更不是端到端验收。
- 本机实际网关127.0.0.1:28600不可达，既有STC库55433被Windows保留端口覆盖；没有绕过上游手工补字段。真实登录/业务请求/客户端缓存与页面未验。本包只能作为候选合并回归，不能作为已验收版本。
- 本机临时Maven reactor使用已有父/Core 0.1.0缓存，正式POM保持原样；QA必须以正式依赖构建。临时POM及本机配置不随包交付。未做性能、HA或全量压力测试。

## 增量Python脚本

随包 `tests/verify_owner_names.py`。依赖Python3及已交付的headless-tests纯Python网关传输基线V1.10.25+V27/V28；沿用其中gateway/accounts配置，不发整套测试、不增加共享依赖。账号须有相应页面及样本可见权限。

从**服务MYSQL0同源用户库**只读导出以下结果为JSON数组users.json（不需要密码/会话等其他列；此临时文件不回传邮件）：

```sql
SELECT userid, username, name FROM stc_tbook_users;
```

此文件仅作独立预期对照，不导入服务、不修改响应。等待目录刷新完成再测试，测试期间不要改用户姓名；有同userid不同姓名的重复行会拒绝验证。

```text
python tests/verify_owner_names.py --self-test
python tests/verify_owner_names.py --suite-dir /path/to/headless-tests --config /path/to/local.json --account trader --users-file /path/to/users.json --from-date 2026-12-08 --to-date 2026-12-08 --observe-seconds 20 --report owner-names-result.json
```

脚本只读今日/历史/提醒及各类视图首两页，逐个报价归属人比对用户表。无样本记BLOCKED，不记PASS；观察期间可由QA正常新增/修改/撤销报价产生推送，脚本自身不写报价。未开启observe-seconds或无推送样本不能证明实时推送已验收。报告不写原始响应或姓名清单。

Java测试：原正式Maven环境下运行OwnerNameProjectionTest、StcUserDirectoryTest、OwnerNameResponseTest、NotificationOwnerNameTest；后两项需要FICC_TEST_PG_URL/FICC_TEST_PG_USER/FICC_TEST_PG_PASSWORD指向**本机专用测试库**（账号可创建/删除临时schema）。未配置会跳过，跳过不能算通过。

QA还需验证：两个不同归属人、不同权限用户、字典新增/改名后下一次返回、空姓名/已停用用户、推送与断线重连，以及同事客户端实际缓存和页面姓名；回传组件提交、构建/部署状态、接口报告和桌面结果。SMTP接受不等于QA合并/部署/验收。
