# V1.10.54 报价管理summary.activeCount

## 基线及修改

用户明确要求基于最新main，起点为主目录main/b700862c（包含Qt去重266308e0及前序V1.10.53交付记录），开发分支codex/quote-active-summary-20261215，完成后合入同一主目录main。

本包是Common＋QuoteSvr增量，前序V1.10.53/163 UID1321041463。QA当前已确认V52 Common 9bc22af、Quote dfa9686；须保留QA的POM/PG10-TBase/配置差异及较新修复，按组件补丁合并，不能用整个旧工程覆盖。V53的Qt补丁已另发，不在本包重复覆盖，QA合并状态仍待回邮。

- Common仅增加协议DTO的可选activeCount及QuoteQueryData.summary，不改同事sc-app-common、不改前端。
- Quote管理View按已有权限/筛选和状态范围统计全匹配集，单View所有者增量维护行方向和ACTIVE集合；初始化/重建复用现有查询列表，普通变更只更新该quoteId，不新增数据库查询或全局锁。关闭/失效释放统计，重查重建。
- open/query、订阅快照/更新、直接query及游标均带summary；字段位置和前端处理见附带简明接入说明。
- 不改报价状态机、排序、分页、权限、前端接口的已有字段含义；不改历史查询、行情/提醒统计。没有配置/数据库DDL变更。

## 实际验证

- Common12项协议定向回归通过，含新增字段编码、旧报文字段缺失兼容。
- Quote10项定向回归通过，覆盖状态而非价格、全匹配分页、页外推送、游标快照、日切失效重建、既有行情统计/排序及查询隔离。
- 真实本机GW12项增量Python通过，真实登录→Quote→Base/CRM与私有订阅；两账号、两只真实券，不手工补上游字段。5笔生成记录（含Unrefer新增）均已经网关删除，隔离schema移除，服务停止。不是性能压测。
- 首轮Python9项后因测试误设“直接删除ACTIVE”失败；产品按原业务规则正确拒绝。已按先Refer后Delete修正测试及清理，保留失败记录，清理首轮5笔后重建隔离库重跑12项通过；未修改业务规则。
- 实际桌面缓存/页面、QA环境、生产和压力/HA未验；未运行全套回归，不能称全部用例或端到端页面验收通过。请QA核对客户端显示和页外统计变化。

## 增量Python

`tools/verify_quote_active_summary.py`，12项，每例代码旁有目的/输入/期望，无C#，无需本轮新增helper或第三方库。使用已交付V25系列 `headless-tests/cgws_ficc_tests/transport.py`、`gateway_wire.py`（与V52已跑通版本相同即可）。Python3.9及以上。

配置沿用QA私有文件：gateway、accounts、allowWrites=true。需要两个不同的可登录测试账号，示例别名observer/trader，以及两只真实存在并可报价的券。运行前启动真实Quote、Base、CRM、登录/网关等依赖并等待就绪；本脚本只访问网关，不直接写库。专用账号在目标两券不得已有任何当日报价（含已删除记录），否则中止；可用隔离测试环境。不要在生产跑本写入回归。

```bash
python3 tools/verify_quote_active_summary.py \
  --config /path/to/qa.private.json \
  --suite-dir /path/to/headless-tests \
  --accounts observer trader \
  --bonds 240210.IB 112584663.IB \
  --report quote-active-summary-result.json \
  --allow-qa-writes
```

结束会先撤销仍有效的本轮报价，再删除，仅处理本轮创建的quoteId；历史/审计仍保留，不是无痕测试。超时未知创建按clientQuoteId查询，未能确认必须人工核对报告，不能当作未创建。

## QA合并验收

先构建Common，再构建QuoteSvr，确保打包引用新Common，沿用现有Jenkins自动配置。检查旧行情/提醒未被补上伪造的activeCount=0。执行增量Python并回传报告、合并提交与部署状态；前端按附带说明读取当前View的summary，另核对有效数与权限/全量筛选一致。QA/生产配置冲突按QA较新实现保留并回传；不授权自动部署生产。
