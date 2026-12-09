# NotificationSvr 同步整改候选 V1.10.40

## 交付范围与基线

全局前序 V1.10.39；Notification 组件前序 V1.10.37，本方组件基线 `9f7fbaa2`，QA 已部署 `rel_1.0.0 d0a7cf8 / Jenkins #12`。本次从本地主目录 `8b933bfb` 建分支 `codex/notification-sync-20261209`，该基线的 Notification 目录与 V37 无差异。目标提交见 manifest。

这是**本方重新实现的候选**，不是合并 QA 回传 `2fc7771`。不要先应用 QA 那份吞吐补丁再叠加本包。仅包含 NotificationSvr 增量源码、测试、源码与Salt同源配置、Python 增量脚本和说明。不改 Common、BondSearch Core、QuoteSvr、客户端、数据库表结构、ATS/GW 路由或现有依赖版本；保留 QA 现有 POM/SQL 打包修复。

## 改动

1. 同一轮重算复用筛选分组的已编译条件和报价属性；下一事件重新准备，不引入跨事件过期缓存。
2. 已读键按受影响集合分批读取，提醒与事件每批最多128条写入；事件尾号每轮查询一次。事务提交后才安装内存结果、推送及回复。连续改价、撤销仍逐事件计算，没有合并成最终状态、跳过中间提醒。
3. Notification 可变状态及单个数据库连接由 `notification-source` 后台线程独占，移除 service 全局监视器。框架通过既有 CedaResultMap 扩展点异步回复；视图仍读取已提交快照，并保留每个会话的视图锁。鉴权在独立准备线程，回复在独立发送线程，不占来源处理者。
4. 在途用户请求最多128个，输入合计最多16MiB；满时返回1009，不执行请求、不退回网关线程做数据库处理。入队不等于成功，停止前未执行的请求不返回业务成功。
5. 有积压时下一轮尽快继续，不固定再等待50ms。调度异常明确记录并进入恢复；独立监测线程检查停滞，不依赖被监控线程返回，也不启动第二个写状态线程。真实 OOM/VM 故障不宣称自动恢复。

## 配置与日志

源码和 Salt 的 `config/service.properties` 同时新增：

```properties
notification.source.stallWarningMillis=30000
```

这是本地处理阶段的停滞告警阈值，启动读取，允许1000～600000ms；不是强制终止正在执行的事务。部署由既有 Jenkins 自动生成，不另需手工复制 example。既有来源队列/单轮预算保持原值。

按用户对3秒过短的反馈，源码和Salt的 `control/NotificationSvr/resourceCfg.ini` 同时调整：

```ini
source.requestTimeoutMillis=60000
```

这是Notification调用Quote内部状态分页/价格快照的单次RPC超时，默认60秒，可配1000～300000ms；不改变前端查询超时，不是整轮恢复总时限。`QUOTE_SNAPSHOT / QUOTE_PAGE / PRICE_SNAPSHOT` 阶段的停滞阈值为 `max(通用告警阈值, RPC超时+5秒)`，默认65秒，避免请求等待中先被30秒监测误判失效。本地计算/数据库阶段仍按通用30秒阈值。延长等待可能增加来源积压，仍需核对队列峰值和持续追赶，不扩大队列或忽略溢出。

- `SOURCE_SYNC state=SNAPSHOT_READY`：全量快照已安装，可能还有积压。
- `SOURCE_SYNC state=READY`：该代次观察到积压已消费完，附报价/价格序列；持续运行仍要观察后续失效、拒绝计数和请求结果。
- `SOURCE_SYNC state=STALLED phase=... stalledMillis=...`：独立监测发现当前阶段停滞，来源失效；不能据此宣称已经恢复。
- `SOURCE_SYNC state=RETRY / FAILED_FATAL`：可重试错误与不可承诺恢复的VM错误分开记录。
- `REQUEST state=SUBMITTED / IDENTIFIED / RECEIVED / COMPLETED`：后台处理的 `queueWaitMs` 包含准备和排队，`elapsedMs` 从提交开始计时，但不包含最终网络发送耗时。

## 已验证范围

- 隔离本机 PostgreSQL 组件回归：55项、54通过、0失败、0错误、1项可选性能测试跳过。旧业务场景包装测试内部另有336条断言、工作集9条、恢复16条；这些不是额外端到端用例数。
- 覆盖259条跨批事务/连续事件序列、第二批失败全回滚、旧已读迁移不覆盖显式未读；连续改价后撤销、备注不重算；慢数据库期间视图只读已提交结果；慢鉴权不阻塞来源消费；调度异常恢复、独立停滞检测、在途边界、停止竞态。
- 使用真实STC框架类验证延迟回复编码与原消息关联；连接对象为测试替身，**不是网关实连验收**。
- JDK8/Maven离线编译打包通过，Python断言自检3项通过。没有进行压力测试。
- 本机真实网关登录 `TransportError`，0次业务查询成功；完整服务双流、实际客户端缓存/页面及目标24万报价规模没有验收。该包只能作为QA候选，不能作为生产已验收版本。

## QA 增量 Python

使用已交付 V1.10.25 纯Python测试工具及 V27/V28 修正后的 `cgws_ficc_tests.transport`、原有连接配置和客户端测试账号；没有新增依赖、C#代码或需要下载的新包。Python3.9+。本包只附变更相关脚本，不重复发送全套测试工具。

部署候选后先确认真实来源同步，再对有通知的专用账号执行：

```bash
python3 tests/verify_notification_sync.py --suite-dir /path/to/headless-tests --config /path/to/config.qa.json --account trader --report notification-sync-readonly.json
```

功能写用例仅在 QA、配置 `allowWrites=true` 时显式开启：

```bash
python3 tests/verify_notification_sync.py --suite-dir /path/to/headless-tests --config /path/to/config.qa.json --account trader --allow-qa-writes --report notification-sync-functional.json
```

每个用例代码均标注目的、输入、预期。覆盖偏好读取、stream/view打开、普通/视图查询、已读修改后可见、同requestId重放、恢复原已读布尔状态、关闭临时视图。空数据账号记BLOCKED。默认只读通过不代表已读写用例通过。写测试恢复后仍留下审计记录、可能改变已读时间，不用于生产无痕测试；恢复失败报告FAILED_CLEANUP。

Java组件测试沿用项目JDK8/Maven依赖，真实PG测试设置 `FICC_TEST_PG_URL / FICC_TEST_PG_USER / FICC_TEST_PG_PASSWORD`，账号需有创建/删除隔离测试schema权限；不得指向生产。本次新增测试均在独立schema工作并清理。

配置检查无需账号，也不连接服务；请指向实际部署文件：

```bash
python3 tests/verify_notification_sync.py --config-only --resource-config /path/to/control/NotificationSvr/resourceCfg.ini --service-properties /path/to/NotificationSvr/config/service.properties --report notification-config.json
```

配置静态通过不等于进程已加载；仍须核对启动日志中的 `sourceRequestTimeoutMillis=60000`。源码/Salt两份配置本机检查均通过。

## 尚未解决，必须继续核对

- QuoteSvr 全量价格快照仍是不分页单响应；内部超时已调整到60秒，但远端过慢、来源积压/溢出仍可导致1009，不能称为根因全治。QA另封 Quote 性能回传 `d996a9b` 仍待独立审查，没有合并进本包。
- 数据库事务与推送仍在后台状态所有者内同步完成；已移除全局service锁、隔离网关请求和已提交视图，但慢数据库/推送仍会暂停来源所有者。没有完成计算、持久化、发送三个阶段的全流水线解耦，不能称为所有热路径I/O已消除。
- 首次重算仍串行，视图快照仍有全量构建成本；来源恢复期间队列溢出仍需全量重同步。没有新增跨代次事务提交的完整原子栅栏或按券并行引擎。
- 请求异步回复需要在QA真实网关核对关联、超时和重试；不得只根据组件测试上线。未验收项继续保留，不通过扩大超时或队列掩盖。

请回传：实际合并提交/Jenkins版本、首载与重同步阶段耗时/序列/积压、上述Python报告、持续改价与撤销的提醒顺序、真实已读推送及客户端结果。先低负载核对正确性；目标规模按此前已确认方案分级执行，不直接无约束并发加压。QA合并、部署、验收分开登记，不部署生产。
