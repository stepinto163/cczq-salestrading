# V1.10.24：剩余期限筛选统一Core（QA回归候选）

## 改动与口径

用户明确要求“去掉这限制，全部和core对齐”。删除Common中`remainingYears`绕过Core的特殊分支，所有SECURITY作用域债券条件统一进入现有Core筛选桥；报价价格、方向、归属权限等仍按原链路处理。

Core现有期限口径为DM `onshore_bond_filter.remaining_tenor_day / 365.0`，存续范围`expired=0 AND deleted=0`，缺失不当0；不再使用FICC按当前日/到期日推算的期限做这项筛选。Core数值IN仍通过现有桥转换为同字段多个EQ，保持离散集合语义；未修改Core。

Quote历史预筛选同时删除该例外。当Core已完成期限筛选、其余条件可以SQL执行时，按Core券集在数据库计数分页，只读取本页快照。分组或未支持SQL的报价条件仍走现有最终匹配，不能宣称所有历史组合都已优化。

前端字段、操作符和请求结构不变。例如：

```json
{"fromDate":"2026-08-05","toDate":"2026-12-02","ownerScope":"VISIBLE","pageNumber":1,"pageSize":50,"filter":{"conditions":[{"field":"remainingYears","operator":"BETWEEN","value":["1","3"]}]}}
```

历史展示快照和`showTenor`未改。筛选读取Core当前DM快照，历史显示保留捕获时资料，两者时间点可能不同。本轮不是历史展示字段回填或重新计算。

## 合并与部署

- 发布序列前序V1.10.23（测试工具，UID1321041354）；产品源码前序V1.10.22（UID1321041352）。本次为Common/Quote增量，非全部组件累计包。
- 后端分支`codex/remaining-years-core-20261207`，起点`b3bec2d8`；其Common/Quote源码与V1.10.22目标`0038e924`无差异。
- 各组件`source.patch`按组件根目录应用，先`git apply --check source.patch`；`changed/`用于核对，禁止覆盖QA已有额外变更。提交号、文件哈希在manifest。
- Common更新后，QuoteSvr和NotificationSvr必须重新构建/打包并确认运行时采用新Common，避免今日、历史、提醒不同口径。Notification自身源码未改，不需前端修改。其余服务没有本轮行为修改，不以旧Common覆盖此依赖。
- 不含数据库迁移、部署配置变动、客户端、Core、Parser或先前暂停的Refer协议。V1.10.22所需依赖和山西Parser交互保持原样；本包不替代尚未合并的V22。

## 实际验证

- Java8、Common/Quote/Notification编译及21项组件测试通过，覆盖Core权威结果、范围/开闭边界/IN、空券集、未安装Core时的残余匹配、报价条件与筛选分组、历史展示和提醒分组。
- 本机完整Quote+真实FiccBase+Registry+数据库启动；132931条真实Core资料，EQ/IN/BETWEEN/GT/GTE/LT/LTE券集与逐行Core值核对通过，未补造上游资料。
- 已有隔离120天×2000条历史数据：日期查询391ms；`remainingYears BETWEEN [0,100]`629ms，240000命中、仅传输50条快照、日志`SQL_FILTER_PAGE`；LTE1为0命中、64ms，与独立SQL计数一致。
- 旧调查同规模期限查询4916ms属于不同时间的测量，只作参考，不是同一进程严格A/B；本轮不是5TPS/30用户并发验收。
- 服务回归直接进入QuoteService处理入口，未经过GW登录/客户端。Notification真实服务推送、QA正式依赖流水线和页面未验，不能作为全部端到端验收通过的版本。
- 首次本机测试受权限环境阻塞；第二次测试错误要求LTE1必须非空，修正为与真实SQL总数核对后，相同负载第三次通过。没有为获得通过修改DM或造出命中数据。

## 增量Python测试

附件`remaining_years_core_regression.py`，依赖Python3、`psycopg2`（或psycopg2-binary）及既有V1.10.4的`ficc_console.py`。为方便执行，同包提供未修改的console依赖并登记哈希。使用现有私有配置的`gateway`、`accounts.trader`、`databases.dm`，需要有效客户端账号登录，DM连接只读。

```bash
python remaining_years_core_regression.py --config /path/to/test.local.json --gateway-script ./ficc_console.py --service QuoteSvr --from-date 2026-08-05 --to-date 2026-12-02 --report remaining-years-result.json
```

选择有历史数据、回归期间不会变化的日期范围，并先确认Core已刷新到当前DM水位。脚本只登录和读取历史/DM，不创建、修改报价。默认单连接串行、180秒外部超时，不是压测。

覆盖七类期限操作、DM逐条值核对、第一页/第二页数量与去重、计数开闭边界恒等式、无条件对照。空历史数据判失败；个别操作符无样本会在emptyCases标明，不能当作存在正例的证明。DM同券不同期限命中时要求核对Core实际快照，不猜测首条。脚本已完成语法和12项离线边界检查，本机尚未经真实GW运行。

请QA回传脚本结果、相应`HISTORY_QUERY`日志模式、运行Common哈希和实际部署状态，并检查今日/历史/提醒同条件一致性。完整端到端未完，按候选回归，不直接宣称生产验收。
