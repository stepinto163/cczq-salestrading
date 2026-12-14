# V1.10.52 main行情中心列排序候选

前序交付：V1.10.51（163 UID1321041458）。适用二期main：V1.10.48＋V1.10.50＋V1.10.51；开发起点776d7d79。不是一期rel_1.0.0的直接覆盖包，不得用旧分支覆盖main；QA既有TBase等现场差异保留，冲突需核对后合并。

## 本轮改动

Common增加单列排序规则与带排名的AVL索引；QuoteSvr接入全部/最优行情View，NotificationSvr接入提醒View。新增可选sort，按全匹配集排序后分页；更新只重建受影响券/提醒的键。没有新增全局锁，比较器只比较预计算的内存值，不查库、不调用CRM/Cal。深页按索引定位，不从第一行跳过整个offset。

字段、空值和同值规则见[前端接入说明](protocols/行情中心列排序接入-20261214.md)。未传sort保留默认行为；最优档选择、同档成员和既有业务流程不变。未修改客户端、同事共享库、BondSearch Core、配置、表结构。

附带修正两项旧ViewCatchup测试前提：全量订阅首帧现为RESET_REQUIRED；恢复测试只暂停旧投影，不再连恢复目录重建一起阻塞。产品恢复行为未改。

## 已验证及限制

- Common 200项：199通过、1项既有可选跳过；Quote相关23项通过；Notification相关30项通过。本机真实PG隔离schema。
- 真实Windows网关、两账号、真实Base资料、6笔报价：38项检查通过，覆盖所有全部行情排序字段、双边价格/报量、翻页、旧默认请求、非法参数、最优成员不变、改量后报价及提醒当前页推送与查询对齐。6笔均已撤销，提醒设置已恢复。
- 本机CalSvr离线，真实计算状态CALCULATOR_OFFLINE：净价/全价等缺值路径验证通过；有计算值的真实全链路待QA补验。混合价类、并列代表量、负数、0、精度、空值及页外删除有组件测试，不能替代页面验收。
- 旧回归首轮两项内部API测试不适配主线，已纠正并8项复跑通过；首轮选券250001.IB在本机资料缺失，改为先核对全部真实基础资料再创建。另一次因异步回填导致跨版本分页中止，脚本已增加真实算价结束前置，未隐藏失败。
- 当前客户端未接入列头及sort；页面端到端未完成。未开展新的万券性能/多用户负载或主备测试，不宣称性能达标或完整验收。
- 本机隔离服务及本轮依赖已停止，两个测试schema已清理；核查有效报价为0，首轮失败创建的clientQuoteId没有生成报价。QA脚本默认仅撤销及恢复设置，仍保留历史。

## 增量Python

新增 `tools/verify_market_sort.py`，用例代码内有目的/输入/预期。依赖已发V1.10.50的 `tools/verify_notification_bounded.py`（本次未修改），以及V1.10.25及后续纯Python `headless-tests/cgws_ficc_tests` 传输基线（transport.py/gateway_wire.py）。Python 3.9+；本脚本不需要C#、数据库驱动或直接数据库权限。不要只把新增脚本复制到缺少既有依赖的目录。

在专用QA环境准备两个测试账号和三只实际存在的券，账号在这三只券上不能已有有效报价。提供现有配置中的gateway、accounts、allowWrites=true；不在包内放凭据。示例：

```bash
python3 tools/verify_market_sort.py --suite-dir iteration1/headless-tests --config local.private.json --accounts trader,observer --bonds 240210.IB,2228017.IB,260210.IB --allow-qa-writes --report market-sort-result.json
```

如脚本和原helper不在同一目录，使用 `--helper /path/to/verify_notification_bounded.py`。账号名称是配置别名。必须使用真实基准券，脚本在创建前通过ficc.base.get核对，不能手填本该由上游提供的资料。运行会创建、修改并撤销6笔报价，保留历史，不用于生产无痕测试。异常清理结果和clientQuoteId保存在同目录`.cleanup.json`，如有未确认创建状态必须核查后再运行。

QA补验：计算器在线时重跑；使用有行权/无行权、净价/收益率混合的真实样本核对所选字段；前端遵照view.ids显示并测试切列/翻页/推送。回传源码合并号、部署号、JSON结果及未验范围。此包是候选源码同步，不授权部署生产。
