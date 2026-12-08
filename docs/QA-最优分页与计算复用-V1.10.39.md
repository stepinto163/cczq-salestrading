# V1.10.39：最优分页与计算结果复用（源码候选）

本包回应QA邮件1321041402：4416只券、第5页50行查询11995ms。用户追加要求：报价生成时已计算的结果必须复用，不能因为展示、翻页或无关字段改变而再次请求计算器。

**本机36项定向组件测试通过；真实网关登录被本机环境阻塞，客户端、QA现场规模与生产均未验收。请按候选源码合并回归，不作为已验收生产版本。**

## 合并范围与依赖

- 发布前序V1.10.38，QuoteSvr组件前序V1.10.33（QA rel_1.0.0 e4e0bfa / Jenkins #14）。根树基线9f7fbaa283739ba6e7f8ad64799b8132ed50e39b继承V33 Quote，已核对两者Quote目录无差异。
- 工作分支codex/best-view-efficiency-20261208，目标提交和每个文件基线/目标SHA256见manifest。
- 仅QuoteSvr产品Java及其测试，另附两份增量Python和说明。没有Common/Core/前端/Parser/数据库表/配置/POM变更。继续使用QA现有Common 0.1.1-SNAPSHOT及SQL打包修复，不能覆盖QA POM或混入旧Common。
- V37 Notification、V38 QtIntake已各自发过，本包不覆盖它们，也不是全部组件累计包。V38回邮1401确认294f404/#9已部署，真实昵称样本仍待验。
- 在QuoteSvr仓库根目录先执行`git apply --check change.patch`，再应用并逐文件比对manifest；若基线不同，保留QA新增修改后逐项合并，不盲目覆盖目录。

## 修改行为

1. BEST视图按用户、过滤条件和viewId保存轻量的券成员、最优档、排序与summary。初次仍需筛选全命中范围并比较最优价；只为当前页构建完整价格簿JSON，不再为4416只券全部序列化和哈希。
2. 同视图翻页复用轻量集合；不变的当前页复用展示行。单券变化更新本券和分页边界；资料/分组失效、停止订阅后查询保留重建机制。保留同价并列、原始价型/精度、负收益率、计算异常信息及全匹配summary。`totalCount`仍为券数。
3. 计算缓存按quoteId及实际计算输入复用：券、输入价、价格类型、输入收益率类型、交易日、清算速度。业务revision、目标展示收益率类型、BaseSvr全局referenceVersion不再触发重复RPC。同一报价在途只排一个任务，一次响应的净价/全价/到期和行权收益率共同复用。
4. 报价上的READY计算快照可恢复到初始内存缓存，不再因为首次展示而重算。显式`stc.cal.clear`或计算器连接变化使缓存换代，禁止把旧快照重新填回；同输入改备注/数量期间的结果写回当前版本，实际改价后的旧结果被拒绝。重新计算结果可更新原READY快照，仍不改变报价业务操作时间/版本。
5. 计算结果回调查本券索引，不再为找代表报价扫描全市场。继续单个有界异步计算线程，不同步等待CalSvr、不因队列满退回请求线程计算。

“不重复调用”指同一报价、同一实际输入、同一计算器有效周期内复用成功值及在途任务。输入变化、显式失效/连接换代、明确重试失败项仍允许必要的调用；不同quoteId尚未合并成跨报价全局计算缓存。

## 本机实际验证

- Common协议10项、Quote26项，共36项；零失败、零错误、零跳过，Maven package成功。使用既有隔离PostgreSQL和小型替身计算器，不能称为真实CalSvr端到端。
- 覆盖当前页补算范围、同页复用、屏幕外回调、跨页总数/summary、最优并列、混合价型/负收益率/原价精度、新旧投影对照、撤回导致页边界变化、重建删除推送、停订失效、构建期间增量追赶、姓名字段。
- 计算复用检查实际计数替身RPC：并发视图、改数量/业务版本、资料全局版本和切换比较口径只调用一次；已存READY首次展示零RPC；每项真实计算输入变化重新计算；清缓存后拒绝旧快照、改价后拒绝迟到任务；计算期间改数量仍写回新版本。
- Python分页检查器5项自检、计算回归入口2项自检通过。Java报告核对见test-results；Python自检不冒充业务测试。
- 尝试既有本地STC数据库启动脚本，仍因监听端口Permission denied失败；真实GW脚本在登录阶段TransportError，0次业务查询完成。没有启动外部QT、没有压测、没有生产操作。

## 随包增量Python

### 1. 小型计算复用组件检查

依赖Python3.9+、QA既有JDK8/Maven及项目依赖，不需账号/数据库/真实CalSvr。基于合并后的QuoteSvr源码执行：

```powershell
python tests/verify_calculator_reuse.py --project-dir E:/projects/cgws-ficc-saletrading-quotesvr --maven C:/tools/apache-maven/bin/mvn.cmd --report calculator-reuse.json
```

Linux使用`--maven /path/to/mvn`。依赖已齐备可加`--offline`。执行CalSvrQuoteYieldResolverTest并校验本次新增用例确实存在且无跳过；180秒看门狗、256MB测试堆。编译原日志只留本机，回传结构化JSON。此入口是组件检查，不是真实服务验收。

### 2. 真实网关只读分页检查

复用已发送V1.10.25及V27/V28补充的`headless-tests/cgws_ficc_tests`纯Python传输和现有JSON连接/账号配置，仍用既有requirements，不发送整套测试集或凭据。默认CREDIT、第1页→第5页→重复第5页→返回第1页，每页50，只执行固定四次业务查询并关闭视图。

```powershell
python tests/verify_best_view_paging.py --suite-dir E:/tests/headless-tests --config E:/tests/headless-tests/config.local.json --account trader --report best-page-credit.json
```

RATE或其他条件用`--filter-file filter.json`，文件内容为单独filter对象，例如`{"market":"RATE"}`。数据不足第5页、过程中序列变化均报BLOCKED，不造样本、不自动加压。记录耗时但没有未经实测的性能阈值。

检查分页行数、券主键/顺序、同页重复、最优档级别、summary边界和跨页一致性。不全量拉取4416只券，因此不把这些断言说成全量summary独立重算；必要时复用V29的verify_view_summary.py在小范围真实样本核对全量计数。

## QA验收重点

- 用原4416券账号/条件对比打开、第5页、返回第一页；不要用空账号低耗时作为规模验收。核对新旧排序、所有最优并列和总券数。
- 同一报价计算就绪后，连续翻页、修改备注/数量和BaseSvr无关券刷新，确认没有新增该报价计算请求；核对四个计算字段。再改价、改交易日/清算速度和触发计算器清缓存，验证必要重算、旧结果不覆盖。
- 当前页/屏幕外报价新增、撤回、改价、计算完成，核对真实推送、同事客户端缓存、页面边界和summary；页面结果尚未在本机验收，需同事客户端回归。
- 可使用现有`-Dficc.performance.trace=true`开关采集FICC_PERF，比较`lockWaitMs`、`phasesMs.bestSelectionAndPage`及新增`phasesMs.bestPageProjection`。本包没有改变部署配置，不要求新增手工配置文件。

## 仍未解决的独立项

- 共享业务锁、参考资料全量刷新、计算回调同步持久化及内部完整价格快照仍有旧热路径I/O/长锁风险，已登记，不能称全部锁竞争解决；真实规模耗时改善需QA证据。
- QA报告settlType=3/4的计算输入限制保持原样，本包不夹带清算编码/业务规则修改。
- 提醒summary新增提醒总数字段仍是独立待办，未实施；不把分页修复当作此字段已交付。
- 回退：仅反向应用本包Quote补丁并重建，无DDL或配置回退；保留V33与QA原有SQL资源打包处理。QA合并/部署/验收状态请分别回邮，不部署生产。
