# V1.10.0：独立FiccBaseSvr候选源码

前序源码交付V1.9.3，邮件UID1321041294。本包是新服务完整源码与消费者增量；不是覆盖旧STC BaseSvr的包，也不是全平台累计包。尚无客户端页面和QA现场验收。

## 最终修改

1. 新工程cgws-app-salestrading-ficcbasesvr，仅供FICC，注册SERVER.FiccBaseSvr。DM有效筛选表定义券集合，DM资料/中债中证估值，IBOR债券库；不再读取或重建STC债券表。
2. FICC_SALESTRADING连接自动创建独立检查点两表，源库只读。保持ficc.reference.sync分页/增量协议、重启检查点；单线程刷新失败保留上次完整资料并标记STALE，初次失败退出。刷新60秒，仍查询源表，不宣称上游CDC。
3. 按QA日期回邮1321041297：含权/永续optionDate取maturity_date_calendar，maturityDate保留最终到期日，remainingYears=remaining_tenor_day/365，showTenor采用DM文本。Common不再覆盖DM期限或缺失值。
4. 已审查并原样采用邮件1321041288的26c25ca中证跨市场修复和测试。组合码扩展成员后选择最新估值，自身编码兜底，删除过滤，中债SQL不变。不得用本包覆盖QA旧STC BaseSvr整个工程。
5. QuoteSvr/NotificationSvr的源码、Salt、integration配置及Common默认目标切到新服务；现有业务接口不变。提供新服务Jenkins/Salt/IDE配置及自动ATS注册，保留既有共享连接和原BaseSvr条目。

## 合并及部署

- 新服务基线33f37ac，独立新工程；QA修复原始作者/补丁单独导入并保留合并历史，最终提交见manifest。包内完整源码不含历史凭据/许可证、JAR、临时文件；运行读取已有ATS_ROOT/control。
- Common、Quote、Notification增量相对48330d76（V1.9.3产品提交），逐项审查合并；若QA已更新同文件，保留其新增功能，不直接覆盖。必须构建更新Common依赖，不能只改两份配置。
- 先完成新服务Jenkins任务并启动、检查日志数据READY及真实接口，再切消费者。QA默认端口18687，检查现有端口安排；部署脚本依赖Python3。新增ATS注册由流水线执行，不手工补example文件。Jenkins实际执行仍待QA验证。
- 旧STC BaseSvr继续服务STC宿主、Parser/Cal原依赖，不能停掉或改其数据表。切换FICC不等于移除平台全部STC依赖。
- 本包不重复包含已发V1.9.1/V1.9.2/V1.9.3的独立组件改动，它们仍需按前序邮件合并；Parser Jenkins清理待QA回传1321041295。ownerUserName延期、文本实验暂停继续保留，不混入本包。

## 前端同事事项（没有客户端源码）

FICC专用`Ficc.BaseService=FiccBaseSvr`、`Ficc.ReferenceSyncEnabled=true`；宿主STC基础数据仍用BaseSvr。清理旧FICC同步检查点后重新全量加载，核对原始FiccReference、客户端缓存及页面。DM的optionDate/remainingYears/showTenor必须直接使用，不能再被旧STC基础资料或本机日期计算覆盖。只切FICC专用通道，不修改整个宿主STC资料服务。

## 实际验证与缺口

- 新服务37组件/真实PostgreSQL临时schema用例通过，无跳过，含QA跨市场测试；Common18通过，消费者构建成功。没有宣称全部后端测试集通过。
- 实际Ubuntu环境按原脚本启动后，真实网关登录及资料同步133页132931券，与DM有效券码集合一致；五只样本通过DM→FiccBaseSvr→QuoteSvr字段对照，474检查通过。Notification偏好查询、资料READY和自动重连已核实，但未验证提醒页面及客户端落库。
- 早期TCP未实际监听、重复码拒绝、刷新OOM均在真实启动中暴露并修正。刷新改为逐行释放源行、共享未变化报文，768MB同等堆限制下后续刷新通过。没有进行压力测试；本机耗时不可外推QA。
- 本机中债/中证估值及隐含评级数据为空：QA原SQL的正例在临时schema验证，**104991.IB及相关跨市场生产数据必须QA回归**，不能把组件SQL测试替代真实估值链路。
- QA须完成：DM范围与现有ACTIVE/未确认报价差集；37重复券码等脏数据；6条到期日/行权日异常与13条期限异常；全量QA数据启动/刷新、掉线恢复；UI缓存/页面。新服务不自动修正异常源数据、不删除已有报价或历史。
- 中证隐含评级暂沿用Core年度历史表，不擅自换未知目录；请确认更小权威最新表后再优化。地区/券种映射来自当前Core口径，未来Core升级须同步审查映射，不增加独立业务含义。

## QA补丁来源

- 声明提交26c25caaa00713b1077dd94fbed10a4c179478cd，rel_0.1.1；本地原样导入16646b6（父不同，不伪称同一Git对象）。
- 0001-fix-ficc.patch SHA256：5b03c78a1f9a5af1c826af18e21b4ff2e9fc70f12393936713414e36c682bdc9。
- DmValuationLoader.java SHA256：074c5694f3baaff440a686b32eae5a11ad2658e515ca933eb3ff6f3cf12b6986。
- DmValuationLoaderTest.java SHA256：aec83ba6da1e61ee4b0ab550945e6517a257afe8087622058af19f6b311595a1。

请回邮各组件最终提交、构建/部署版本、新服务启动记录、估值正例请求响应及页面结果；SMTP接受只代表发送，不能标成QA已合并/部署/验收。
