# NotificationSvr同步1009整改回传审查

## 结论与来源

- 结论：请求修改，不合并、不部署本候选。并行纯计算、提前追赶、周期任务异常可观测的方向有价值，但存在新引入的推送乱序/失败丢失问题、未经用户确认的提醒语义变化，以及恢复路径和资源边界缺口。
- 来源：163收件UID1321041412，2026-12-09 15:27:18；QA分支`perf/notification-source-throughput-20261209`，基线`d0a7cf8`，目标`2fc7771`（邮件声明；未从内网Git远端验证提交）。
- 原包`cgws-salestrading-notificationsvr-throughput-review-20261209.zip`，SHA256 `b98aeb631007c922548f499dd4022c16ad28d28271ee63466fbd62ca4644a8d6`；汇总补丁SHA256 `53dc97a5424c71ecf06a1bc2b541a9a59e741ef925a64c413beff97c44cfb4c7`。
- 本地比较基线main `8b933bfb7bf9ce0e1ec3bb94d0d8110d4be5278a`。原件和隔离探针位于`.tmp/notification-sync-review-20261209`，未覆盖活动源码，未运行附件jar。
- QA明确尚未部署；20项定向组件通过是QA报告，不等于本机复跑或端到端验收。全套62项中1失败、28跳过；“既有失败”需同基线复跑，未改SQL文件本身不足以证明与本改动无关。

## 必须整改

### 1. P1：锁外flush缺少单写者，同一流可以乱序（本机已复现）

位置：回传`NotificationService.java:672-680`，`NotificationResource.java:435-438, 499-502`。

`flushPushes`在业务锁内取出并清空列表，随后锁外发送。后台和前台请求finally均可调用该方法。线程A取序号1后暂停，线程B取序号2并发送，A恢复后发送1；本机直接编译回传源码的方法探针实际得到`[2,1]`。下游按序列检查可能触发缺口/重同步，客户端具体反应未实连验证。heartbeat/reset另有直接publish路径，未纳入同一序列发送者。

要求：按输出流或统一有界输出队列由独立单写者按生成顺序发送，所有UPDATE/EVENTS/HEARTBEAT/RESET同序管理；不能通过重新持有业务锁完成网络发送修补。

### 2. P1：发送异常后未发送消息丢失（本机已复现）

位置：同上。批次取出即清空，若第一条publish抛异常，循环退出，剩余消息没有重入队、重试或显式流失效处理。方法探针两条消息中仅第一条被尝试，第二次flush无操作，pending=0。

要求：定义发送游标、失败保留/重试、序列及重置策略；保留有界资源与完成语义。不能把“队列已取走”视为发送完成，也不能吞异常继续冒充成功。若发送结果未知，明确下游去重/重放语义。

### 3. P1：批量只算最终状态改变了业务提醒记录，未经用户确认

位置：`NotificationResource.java:406-436`。多条消息只apply、合并scope，最后重算一次。创建后撤销、同一报价连续改价、条件短暂命中后退出，都可能省略本应产生的中间提醒和事件。邮件已明确承认创建后撤销场景，却同时称sequence语义不变，不能据此当纯性能重构合并。

要求：默认保留现有提醒语义；可批量持久化/批量发送，但不能默认省略业务转换。若只保留最终状态，必须先由用户确认产品语义，并列出所有受影响提醒类型与已读/审计/弹窗行为。

### 4. P1：同步恢复的主要重算路径仍然串行持锁，且数据库I/O未拆出

位置：`NotificationResource.java:345-351` → `service.priceMessage` → `NotificationService.recompute:517-520`；`commit:576-655`。

恢复仍通过priceMessage调用`compute(input,null)`，而且处于`synchronized(service)`；新线程池只接到恢复后的增量批处理。提交继续在service锁里begin/save/readTime查询/commit。版本冲突回退`recompute(input.scope)`也回到整段锁内计算。慢数据库和初次全量重算仍阻塞共享状态；source线程在恢复和等待Future期间仍不消费incoming。

要求：首载/重同步纳入同样的锁外计算流程；数据库由有界独立异步流程按序提交，明确提交成功、内存可见、推送顺序和失败恢复，不简单移走锁或提前宣布成功。版本过期重新调度，不能回退锁内全量计算。

### 5. P1：增量capture复制全量目录，无界任务队列会放大内存压力

位置：`NotificationService.java:528-571`；`NotificationResource.java:277`；`NotificationRecomputeEngine.java:52-70`。

即使只有少数券改变，每轮仍复制全部books/quotes/notifications的Map和quoteInputs状态，遍历编译所有分组；这是浅拷贝，但Map条目与临时容器的分配仍与全库规模成正比，不能称为只处理本次变化。`newFixedThreadPool`使用无界等待队列，每只券提交一个任务并持有全部Future；全量8万券会创建8万个任务/Future，且没有整体截止时间或异常/中断后的全任务取消。不是8万线程，也没有证据断言必然OOM。

要求：共享有版本的只读目录、仅捕获必要作用域；限制在途分片数和队列容量，按固定数量分片而不是一次提交全部券；超时/中断/代次变化取消并回收任务。以实际堆分配、存活对象和队列峰值验收，不能只比较输出结果。

### 6. P1：STALLED检查与被监控任务同线程，不能监测真正挂住

位置：`NotificationResource.java:455-463`；`NotificationRecomputeEngine.java:61`。

guardedTick先执行tick，返回后才检查stalled；若tick卡在数据库、publish或无超时Future.get，检查永远不会运行。新增Guard能拦截部分逃逸Throwable，但不能据此声称解决线程阻塞/全部Error恢复；模拟throw new OutOfMemoryError也不代表真实耗尽内存后能可靠记录日志和恢复。外围stalled/logger部分也未包含在runGuarded范围内。

要求：独立低开销监督调度、进度/阶段时间戳，明确任务失败与真正停滞的区别；不能强行并发启动第二个写状态线程。取证缺少Error堆栈时，“10:17因Error终止周期调度”仍只能写成假设。

### 7. P1：并行结果未校验源generation、参考资料版本与就绪状态

位置：`NotificationResource.java:433-435`；`NotificationService.java:576-580`；`referencesChanged`。

计算前有ready/generation检查，但计算完成提交仅比较service.stateVersion。连接断开或队列溢出只改变Resource的sourceGeneration/ready，不改变该stateVersion；旧计算仍可进入commit并发布。参考资料变化也没有纳入该版本。需把源代次、参考数据版本及关键配置版本纳入输入和提交校验，在统一并发协议下拒绝过期结果。不能只在提交前无锁if检查后即认为原子保障成立。

## 不在本补丁内、仍需跟踪的同步前提

- QuoteSvr价格快照仍全量单响应；source.requestTimeoutMillis默认3秒未变。不能将此候选称为同步1009全面完成。
- READY仍在安装快照后、积压消费前输出；验收必须包含增量追平和持续处理，不能只看READY。
- 本轮未处理报价大批确认上限；该项已由用户明确暂缓。

## 本机实际验证

1. 原包manifest列出的23个文件SHA256全部一致。
2. 相对本地当前Notification模块`git apply --check`通过；仅检查，没有应用到活动源码，不代表QA基线/原始Git历史已合并。
3. 回传9个main Java源文件与本地既有依赖编译通过；编译进程上限384MiB、60秒超时。
4. 两项真实方法隔离探针复现：并发flush发送顺序`[2,1]`；发送异常`attempted=[1], pending=0`。运行上限128MiB/2CPU、15秒独立进程超时，仅两个线程、无数据库/网关/业务写入，不是压测。
5. 为隔离队列方法，探针绕过数据库构造器，仅初始化方法所需字段；因此不能据此宣称完整服务或端到端已验。完整PG集成、真实双流同步、客户端及目标规模性能未运行。

## 回传修正后的最低验证范围

- 同流并发发送、UPDATE与HEARTBEAT交错、发送异常后恢复、序列连续且无静默丢失。
- 串行原版与改造版逐事件结果对照，覆盖改价/撤销/恢复/已读/分组变化；不能只用新引擎串行对新引擎并行作为业务等价证据。
- 初次恢复及断线重同步期间持续增量；计算中断线、队列溢出、参考数据刷新、用户偏好变化，旧任务不提交。
- 慢DB/发送/计算任务不让监督线程失效，不阻塞无关用户；有界队列及峰值堆可测量。
- 按既定小负载到目标规模分级测试，记录阶段耗时、输入/应用/计算/提交水位、积压峰值、失败与GC；未经真实验证不得发布为已验收版本。

本报告为审查与退回修改要求，不授权部署生产，也不批准省略中间业务提醒。
