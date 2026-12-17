# V1.10.57 最优行情和提醒点差候选

前序交付 V1.10.56（UID1321041471）。开发起点为最新主目录 main/9252745b；组件基线取已发 V56/main9989affc。此次仅 Common、QuoteSvr、NotificationSvr 增量源码和测试，基于已有 V1.10.52 列排序能力，不是覆盖一期旧分支的全量包。保留QA较新配置及其他改动，冲突请回传，不整目录覆盖。

## 内容

新增 `ofrBidSpread`、`ofrBidSpreadUnit`、`ofrBidSpreadConverted`，计算完全对齐用户指定12/17同事客户端源码。信用最优、利率最优及报价提醒支持 `sort.field=ofrBidSpread`；查询、分页、实时推送一致，空值最后，同值更新时间降序及稳定ID升序。未传sort仍沿用原顺序，不改变收益率选最优规则。

计算仅使用已有内存报价/换算快照；最优点差随选定代表预计算，排序不增加外部调用或全局锁。提醒按触发报价对计算，不用整券行情代替。转换字段变化也参与行情缓存失效。没有数据库迁移、配置变更、前端源码、同事共享库或Core修改。本次不包含尚未确认的对价筛选和QT Parser覆盖设计。

先构建/安装Common，再构建QuoteSvr、NotificationSvr，部署时确保两服务实际使用本次Common，不能只替换服务Jar。前端接入见 `docs/protocols/最优行情和提醒点差接入-20261217.md`。

## 验证及未验范围

- Common 15、Quote相关42、Notification相关16项通过；另1项9800条性能样本按环境开关跳过。合计73通过、1跳过。真实本机PG隔离库参与组件回归。
- 真实网关、Base、Quote、Notification、两账号和三只真实券：12项检查通过，覆盖正负点差、信用/利率、无到期收益率的原始行权报价、ASC/DESC跨页、行情和提醒改价推送、Refer后的单边清空与提醒移除。
- 本机CalSvr缺匹配Windows QuantLib原生库，真实混合价类及同净价分支两项未验，脚本明确返回PARTIAL；组件覆盖对应公式但不能替代真实换算。请QA在计算器在线时补跑。
- 前端缓存及页面没有运行，未完成页面端到端验收。未做新性能压测、HA或生产验证。此包为待QA补验候选，不称为全部验收通过，不授权生产部署。
- 首轮组件发现保留页内补算字段的回归问题，已修复后42项通过。真实接口首轮空值断言失败源于既有STC网关省略null键，已核查源码并修正测试/说明；空值不当成0、不修改共享网关。
- 启动中曾触发4GB空闲内存保护，服务自动停止；按用户授权暂停VS Code Java语言服务后复测。最终24笔测试报价全部REFERRED、两个账号设置恢复，隔离服务和schema清理，原有PG保留。

## 增量Python及运行

新增 `tools/verify_ofr_bid_spread.py`，各场景代码内注释目的、输入、预期。Python 3.9+、标准库；无C#、不需DB直连。依赖已交付V1.10.50/V1.10.52的 `tools/verify_notification_bounded.py` 和 V1.10.25及后续 `iteration1/headless-tests/cgws_ficc_tests/transport.py`、`gateway_wire.py`，本次均未改变、不重复覆盖；所需SHA256见证据JSON/manifest。

```bash
python3 tools/verify_ofr_bid_spread.py --suite-dir iteration1/headless-tests --config local.private.json --accounts trader,observer --bonds 240210.IB,2228017.IB,260210.IB --allow-qa-writes --report spread-result.json
```

配置沿用已有gateway/accounts结构，两个参数账号为配置别名，且须 `allowWrites=true`。使用专用QA账号，两账号在三券上不能有既存有效报价。三券须真实存在且覆盖CREDIT/RATE；至少一券有行权属性可覆盖原始行权但无YTM情形。脚本先查真实基础资料，禁止手填换算值绕过上游。

每次创建6笔，修改、Refer并恢复设置；保留历史，不能用于生产无痕测试。异常时查看同名`.cleanup.json`核查不确定提交。退出码0表示脚本范围通过，3表示Cal前提不足PARTIAL，2表示失败。脚本有真实订阅推送检查，不以查询成功代替推送。用已有独立看门狗控制运行时间/内存，不开并发压测。

请回传合并提交、部署号、Python报告、Cal在线两项及页面排序/清空/翻页结果。旧包V53/V55/V56隔离FIX和页面待验事项继续保留，本包不代替这些验收；V56据UID1321041473已合Qt 6a078f0、Jenkins#12部署，16例隔离回归仍未执行。
