# V1.10.60 同净价／全价点差方向候选

前序邮件交付为 V1.10.59（独立 Parser 开发分支，UID1321041490，仍暂缓部署）；本包适用生产 main 的 V1.10.58 基线，开发起点 main/bb6cde14。V59 不是本包依赖，不合入 Parser 候选。请保留 QA 较新改动，有冲突回传，不用旧源码整目录覆盖。

## 改动及兼容

- 两侧同为净价（quoteType=2）或同为全价（3）：ofrBidSpread 改为 Bid−Ofr，单位 PRICE、converted=false。
- 同收益率及混合计价的公式、最优档选取、排序字段名、空值与同值排序均不变。信用最优、利率最优和报价提醒共用 Common 公式。
- Common 有产品改动；QuoteSvr、NotificationSvr 增加回归测试，需重新构建两服务以带上新 Common。无表结构、配置或前端源码变更。
- ExerciseFlag 没有修改：报价 yieldType=2（行权）对应行情 ExerciseFlag=0；yieldType=1 对应 1。用户提供的 12/18 16:38:40 两条生产推送中，同一笔报价映射正确。本地真实接口及组件转换测试同样正确，不能把 0/1 反过来改。

## 实际验证和未验范围

- 19 项定向组件回归通过：Common 5、Quote 9、Notification 5；另有一项需 DB 前提的 BestPriceViewRegressionTest 跳过。
- 组件覆盖净价／全价正负零差、升降序、空值、提醒增量重排；新增行权标志测试覆盖双方向、FULL/BEST/DEPTH/分页最优投影和到期→行权→净价→全价→到期的增量切换。
- 本机真实 GW/Base/Quote/Notification 两账号三券：13 项通过，含行权/到期标志、原收益率点差、两市场排序分页、查询与推送、撤单清空及提醒移除。
- **PARTIAL：本机 CalSvr 不在线，净价／全价最优选档所需收益率换算缺失，本次改动的净价／全价真实查询推送和原混合计价实连未完成。组件通过不能替代这部分验收。** 请 QA 在 CalSvr 正常环境运行增量脚本后再决定部署。
- 客户端缓存／页面未运行；无压力测试。测试共创建 12 笔报价，均已 Refer，设置已恢复，两个隔离 schema 与自建服务已清理，原 PG 保留。

## 增量 Python 与运行

本包附 tools/verify_ofr_bid_spread.py，每组用例写明目的、输入、期望。Python3.9+ 标准库，无 C#。复用已交付 V50/V52 的 tools/verify_notification_bounded.py 和 V25 及后续 headless-tests 的 transport.py/gateway_wire.py；本次未改，不重复覆盖，哈希见证据与 manifest。

```bash
python3 tools/verify_ofr_bid_spread.py --suite-dir iteration1/headless-tests --helper tools/verify_notification_bounded.py --config local.private.json --accounts trader,observer --bonds 240210.IB,2228017.IB,260210.IB --allow-qa-writes --report spread-direction-result.json
```

沿用既有 gateway/accounts 配置且 allowWrites=true；两专用账号、三只有效券（含信用、利率及含权券），这两账号在所选券上应无有效报价。各服务注册就绪、Notification SOURCE_SYNC READY，CalSvr 能对所选券算价。脚本创建六笔测试报价并调整价型/价格，最终 Refer、恢复设置，仍会留历史，不能用于生产无痕测试。异常先查同名 cleanup.json，不盲目重跑。

新增净价／全价用例分别在信用和利率券上使用 Bid/Ofr=100.3/100.1、99.9/100.1、100.1/100.1，期望 +0.2/−0.2/0、PRICE、false；核对两服务升降序查询及真实推送。若计算器前提缺失，明确 PARTIAL，不能算通过。

## 前端接入说明

接口字段不变，直接使用后端 ofrBidSpread、ofrBidSpreadUnit、ofrBidSpreadConverted，并沿用已有排序请求。若客户端仍自行计算同净价／全价 Ofr−Bid，会与本次后端约定相反；请同事核对三页展示。前端源码不在本包范围。

请回传组件合并号、构建部署号、完整 Python JSON、信用最优／利率最优／报价提醒页面结果。此包为待验收候选，不授权直接部署生产。
