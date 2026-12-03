# QtIntakeSvr 单条冲突不阻断接入 — V1.10.11

前序交付：V1.10.10（163 UID1321041321）。本包是QtIntake增量修复，不是所有服务的累计全量发布。

## 业务规则
同一事件再次到达而内容不同时，保留第一次记录，跳过本条冲突副本，后续报价继续接收和转发。原事件标识、普通重放去重、群路由规则不变；不把冲突自动当更新，不创建新事件绕过去重。
日志为 WARN INBOX state=DISCARDED reason=EVENT_CONTENT_CONFLICT，含requestId、原记录状态及内容哈希；原始FIX沿用现有DPS日志与字节上限。不新增冲突队列或人工处理流程，不声称冲突副本会入库。用户已确认最多跳过本条。
仅真实持久化故障（例如无法写盘、收件箱满）继续沿用原处理，本包不调整它们。

## 合并和部署
仅改QtIntakeSvr两个生产类DurableInbox、QTradeFixReceiver，以及对应回归测试；客户端、Quote、Common、协议和配置无需为此修改。保留void enqueue公共入口，新结果入口用于避免把丢弃消息误记BUFFERED。
QA 2026-12-02源码邮件UID1321041323内QtIntake rel_1.0.0的这两个生产文件和两个既有测试文件，已与补丁前源码逐字节核对（忽略CRLF差异），完全一致。
在QtIntake源码根目录执行 git apply --check qtintake.patch，然后git apply qtintake.patch。保留QA自己的pom及配置；不得用本地旧工程pom覆盖QA。重新构建部署QtIntake；无需停Quote/Notification。
如果故障实例已经因旧代码停止接入，需部署后启动/重启QtIntake恢复连接；新代码不能让已停止的旧进程自动恢复。保留现有FIX store和收件箱，不清空去重记录。故障期间消息是否补齐需对照QT日志/序列和业务记录，不能以恢复连接代替完整性核对。

## 增量Python测试
Python3.9+标准库，无pip依赖。依赖QA已有Java8、Maven、工程依赖缓存（含Common0.1.1、QuickFIX/J2.3.1、JUnit5）；沿用工程原测试资源和QTradePublishTest。脚本不发送外部QT，不需要账号或数据库。
源码合并后运行：
python3 verify_qt_replay_conflict.py --project /path/to/qtintakesvr --maven /path/to/mvn --java-home /path/to/jdk8 --offline --report qt-conflict-result.json
Windows的--maven可传mvn.cmd完整路径。无缓存时去掉--offline，使用工程既有Maven仓库配置。脚本有180秒进程超时，不是压测。
覆盖：四种既有记录状态、重启后冲突、重复冲突、普通重放、原记录不被覆盖、后续正常消息、真实写失败、丢弃不误报BUFFERED；实际本机FIX socket登录/接收冲突后保持连接、接收下一条并经转发器处理。下游应答使用测试替身。

## 实际验证与未验范围
本机全模块64项：54通过、10项数据库归属测试因未配置数据库跳过；增量Python实际运行20项全部通过。初次受限环境阻止本机socket，获得本机网络执行权限后重跑通过；不是修改业务断言规避失败。
未完成外部QT→部署QtIntake→运行中QuoteSvr→数据库/客户端的端到端验收。本次是候选源码，请QA先回归，不能称全链路已验收。现场冲突两份原始报文尚缺，未判断具体哪一字段改变。
QA请用隔离FIX接入环境按正常A、同事件不同价格A、正常B顺序发送，确认只有原A和B进入报价、A原值不变、无断连、没有冲突副本落库；随后重启重放确认不重复建单，并回传版本、日志和业务记录核对结果。不要对真实QT直接伪造报文。

## 尚未交付事项
核对主仓、活动backend差异与台账：前一任务的Common文本筛选、Quote基础资料锁外读取/行情增量、Notification增量重算仍在开发验证中，保留待交付，不混入此紧急单点修复；docs/sql/README.md既有无关改动不打包。没有把这些事项算作已完成。既有生产CRM清空修复漏合并、QA基线源码待回传仍需跟进。
