# V1.10.8测试增量交付：10000报价、30独立用户

## 结论

整体未通过P95≤1秒要求，不能作为容量验收。V1.10.7源码已先发送（UID1321041317，Quote c812669e），随后才开展本测试；本次V1.10.8只补充Python测试脚本和结果，**无新的服务源码、配置或数据库迁移，不需重建服务**。

经真实Gateway逐批创建并确认10000条ACTIVE报价，30个不同本机账号，334种真实DM债券、30个CRM联系人（26家机构）。数据库核实数量，没有直接向quotes表插入模拟报价。准备过程按20条一批顺序执行。并发业务是30用户登录后两轮：直接报价查询MINE（约334条/人，取100条）、历史查询MINE（取50条）、全市场BEST视图（取100行）、get/修改一笔报价/关闭视图。不是30用户同时登录容量测试，不是10000行UI渲染测试。

## 实测

| 接口 | 成功样本数 | 客户端成功样本P95 | 服务端初次等待共享锁P95 |
|---|---:|---:|---:|
| 直接报价查询 |54|855 ms|48 ms|
| 历史报价查询 |54|559 ms|42 ms|
| 最优视图打开 |48|18591 ms|188 ms|
| 报价get |48|12410 ms|12381 ms|
| 报价修改 |48|5141 ms|3560 ms|
| 最优视图关闭 |48|3480 ms|3459 ms|

共300个成功请求，6个用户请求超时；6次视图关闭清理也因连接已断开失败。表中是成功样本分位数，**不包含超时样本，不能据此宣布查询在任意交叠情况下达标**。后续统一清理完成，10000报价最终全部DELETED、30测试账号已删除。

最优视图捕获快照P95约1.62ms；完整构建/追赶约18.40秒，最后追赶阶段约10.53秒。该最后阶段计时包含等锁及合并/安装，不等于单次持锁时间。get约12.38秒几乎全部是初次等锁；修改事务SQL本身P95约5.3ms，客户端视图维护和推送阶段约168ms。证据支持继续检查最优视图追赶/安装与共享锁排队，不能把问题简单归为历史SQL或全部归为数据库写慢。

Quote堆仍3GB，监测窗口Full GC没有增加，无OOM。单次线程快照未碰到BLOCKED线程，不覆盖此前阻塞时刻；请求级锁计时才是本轮主要阻塞证据。

## 必须保留的数据限制

抽样来源是FiccBaseSvr真实DM资料。事后核实：10000条中7458条CALCULATION_FAILED、2542条CALCULATOR_BUSY，CalSvr日志返回债券不存在。连既有2228017.IB和250001.IB也返回1004；按既有Ubuntu脚本重启CalSvr后仍如此。因此本轮混入计算失败/重试更新压力，**不是10000条计算READY报价的正常业务容量测试**。没有手工补字段、伪造READY或修改STC/DM源数据绕过问题。正常样本复测在本机被CalSvr资料缺失阻塞，需QA完整环境补验。

## 下一步建议（尚未修改）

1. QA先验证CalSvr实际已加载债券范围及样本计算成功，再跑同等数据规模，分开记录READY和异常计算场景。
2. 最优视图仅对变化证券局部重算；避免最终锁内追赶重建整个视图，最终锁内只安装经过版本验证的结果。必须保持初始快照和后续推送序列连续，不能简单去锁。
3. 对同时构建同类视图的计算做有界并发/可复用快照；对计算失败重试设置可观测的退避和限流。不得通过无限加线程把CPU/堆压力转移到别处。
4. 此后再验证全业务P95≤1秒；不能把本次查询锁外优化当作已经解决全部共享锁。

## 增量Python

附件`quote_contention_regression.py`放在既有headless-tests目录，复用V1.10.1的cgws_ficc_tests/database.py和psycopg2、V1.10.4的ficc_console.py；不依赖GUI或C#桥接。本地私有配置需要gateway、databases.ficc、accounts、30条loadActors（accountRole/securityId/institutionId/contactId）及allowWrites=true。账号必须专用且无ACTIVE/PENDING_CONFIRM旧报价。脚本不会创建账号或修改基础资料；本机账号由管理员按明确授权临时建立。

先短测并检查结果，不自动增压。以下大规模命令仅在确认目标环境和压测授权后运行；state必须是不存在的新路径，prepare/run/cleanup共用同一个state。

```powershell
python quote_contention_regression.py --mode prepare --config config.local.json --python-gateway ../ficc-api-client/ficc_console.py --state contention-state.json --report prepare.json --users 30 --quotes 10000 --max-seconds 900 --approved-load
python quote_contention_regression.py --mode run --config config.local.json --python-gateway ../ficc-api-client/ficc_console.py --state contention-state.json --report run.json --users 30 --quotes 10000 --cycles 2 --max-seconds 180 --approved-load
python quote_contention_regression.py --mode cleanup --config config.local.json --python-gateway ../ficc-api-client/ficc_console.py --state contention-state.json --report cleanup.json --users 30 --quotes 10000 --max-seconds 900 --approved-load
```

首轮压测脚本未阻断非READY样本，此次已补强：prepare在写报价前逐券真实调用CalSvr，要求成功且有yield；每批确认后等待计算READY，run再检查全部READY，否则停止。可在私有配置loadSecurityIds指定经过业务确认的真实债券集合，不提供则从Base前1000条未到期债券取样。补强后的缺券阻断已在本机真实验证，写入0条；正常READY全流程因本机资料缺失仍未完成。上述10000条失败报告来自补强前，不能写成补强后正常容量通过。外部看门狗会终止超时进程；失败后仍需运行cleanup，按唯一clientQuoteId前缀找回无响应但已提交的报价。保留审计记录、不物理删除业务历史。

请QA回传：V1.10.7合并/部署版本、CalSvr数据覆盖/成功样本、READY比例、请求超时与逐接口P95、GC、共享锁及视图追赶阶段证据。该交付是失败报告与复测工具，绝非已通过容量验收的版本。
