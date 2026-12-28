# QA RecommendSvr报价数据源核查（2026-12-28）

来源：163收件1321041581，2026-12-28 13:21:42；QA提供rel_0.1.0/6b9d5cd源码快照（非旧master）。ZIP SHA256：45fe72cd0493c583d29d586cbf06ff0b21111049dc0663790205479656fbd5c5，已核验。源码只读解压至`.tmp/qa-recommendsvr-20261228/source/cgws-ficc-saletrading-recommendsvr`，未合入活动源码、未执行附件、未运行服务或查生产库。以下属于静态调用链分析，不代表已验证线上路由或部署参数。

## 结论与更正

此前按本机QuoteSvr内置RecommendationService回答，不能代表此独立RecommendSvr的最新实现。独立服务不调用QuoteSvr按ID查询，也不订阅它的报价流；在线请求经RecommendResource→RecommendationService→SnapshotStore，直接同步读取数据库。

```mermaid
flowchart LR
  H[QuoteSvr quote_history_daily] --> D[每日聚合 recommendation_daily]
  T[历史成交 his_trade_detail] --> D
  D --> E[本券推荐：按日期现算]
  H --> Q[本券报价证据]
  T --> C[本券成交证据]
  Q --> E
  C --> E
  T --> B[批处理本券快照]
  B --> S[相似券／相似机构快照]
  DM[DM债券属性] --> S
  S --> R[recommendation_snapshot]
  M[数据侧模型] --> V[recommendresult_daily]
  E --> O[个性化排序／权限处理／分页]
  R --> O
  V --> O
  O --> F[ficc.recommendation.query]
```

## 各路径读取位置

| 路径 | 在线读取 | 上游来源及时间口径 |
|---|---|---|
| ExactBond 本券 | recommendation_daily；按需再读his_trade_detail和quote_history_daily补证据 | DailyAggregateBuilder将成交+报价按券、方向、机构、内部交易员、日期、来源聚合。在线按请求startDate/endDate融合两类指标打分；证据每机构最多3条，优先成交、没有才取报价 |
| SimilarBond 相似券 | recommendation_snapshot的对应scope | 批处理ExactBond成交快照加DM债券属性形成相似券结果；不是在线取QuoteSvr当前报价 |
| SimilarInstitution 相似机构 | recommendation_snapshot的对应scope | 批处理结合ExactBond快照、成交、报价及归属关系生成 |
| v4 | recommendresult_daily | 数据侧维护，按券取最新stat_date，最多200行；不使用请求日期窗口，evidence为空。recommend.v4.enabled默认true |

Combined合并上述启用路径，然后做个性化分数、排序、分页和OWN/ROUTE/共享交易员展示处理。报价/成交/模型的来源schema分别由source.quote.schema、source.trade.schema、source.v4.schema决定；附件配置均指向ficc_salestrading3，但不能由此断言生产最终配置。推荐服务自己的聚合/快照表使用db.schema。DM另走其数据源供批处理用。

文档给出的调度是每天06:30刷新日聚合、每周日04:00刷新相似快照，外部cron驱动；不是服务内报价事件触发。未核实生产crontab。QuoteSnapshotBuilder还存在但配置明确未纳入定时调度，不能把它的“仅无成交券用报价兜底”旧逻辑等同于当前在线ExactBond（当前是成交与报价融合）。

## 报价原表具体筛选

DailyAggregateBuilder.loadQuotes和SnapshotStore.loadQuoteEvidence均读取quote_history_daily，先按operation_date区间，再按quote_id取最后记录，并要求snapshot.tradeDate落入请求窗口、status为ACTIVE/REFERRED、statusReason不为PENDING_EXPIRED、机构名非空。在线证据先按security_id过滤，每机构取最近3条；报价方向价格数量取snapshot，数量按quantityUnit折万元，输出updateTime只保留stat_date日期。

这不是全量QT原始报价：未确认、没有机构名或不满足窗口条件的记录不参与，来源并不限QT（人工等满足条件的正式报价同样参与）。撤过的正式报价仍作为历史偏好依据，不等同于当前仍可成交报价。

## 与NickID回价相关的发现

1. 报价证据的quoteId取quote_history_daily.quote_id，才是可用于ficc.quote.get尝试取原报价的ID；还须通过QuoteSvr当前用户权限并确有记录。
2. 成交证据也使用名为quoteId的字段，但值实际来自his_trade_detail.trade_id（SnapshotStore:452及SnapshotBuilder:688）。当前未提供明确的evidence来源类型，不能将所有evidence[].quoteId统一交给QuoteSvr查询。这是对前面泛化建议的更正。
3. 报价证据提取没有选择snapshot.source.counterpartyId；最终推荐结构也没有NickID。QuoteSvr快照原有source并不意味着推荐服务自动透传了它。v4的evidence为空，更无来源报价ID可回查。
4. 内部institution_id主要是机构名生成的INST-摘要，不是直接使用CRM机构ID，不能拿它当CRM主键去做账号转换。
5. 当前报价证据也没有提取contactName/quoteType/yieldType，推荐顶层quoteType/yieldType明确为null；回价交易要素应读取真实报价或另有明确依据，不能凭latestPrice猜口径。

建议先明确证据类型（QUOTE/TRADE），报价证据使用真实quoteId；只有QUOTE证据且可见时才按ID取QT来源并回价。成交/模型推荐按其机构联系人另行选择Venue收件人，不把trade_id冒充quoteId。若补NickID，须遵循现有OWN/共享/ROUTE权限；本次不擅自改协议或代码。

## 需继续核对的实现风险

- 最新本机QuoteSvr的DailyQuoteHistoryMigration版本7明确quote_history_daily主键仅quote_id，每笔仅保留最终版本，operation_date是最终操作日期，业务日期查询用quote_time。推荐代码仍有“一笔报价每天一条”的旧注释，并过滤operation_date和tradeDate两个窗口。例如tradeDate=12/24、最终操作=12/28，查12/24—12/27会在第一层排除。此行为由SQL可确定；生产表版本、期望统计口径和影响数量尚未实测，不直接判定线上故障。
- Similar*优先取与请求有交集的最新快照窗口；无交集还会回退最新窗口，并非严格按用户日期重算。v4独立取最新日期。请求返回的起止日期不代表四条路径都按此区间计算。
- 线上每次查询直接读DB，SnapshotStore单Connection+共享synchronized(lock)，锁内执行SQL、取回并构造JSON。所有用户数据库操作串行，且请求异常会重连后重试一次；这是明确的扩展性风险，与项目热路径原则不符，但未压测，不能声称具体耗时。分页在候选全取回并排序之后执行。
- 每机构最近3条证据按机构分区、未按side分区；服务将同一机构证据数组供不同方向推荐使用。证据不必同向，若用于自动回价必须明确选择某条报价，不能默认第一条就是当前方向。
- 分数主要来自批次聚合，而本券证据查询会读当前持久历史；新证据与评分可能处于不同刷新时点。是否要求实时纳入推荐，需要另定产品口径。

## 定位入口

相对上述解压目录：
- src/main/java/ficc/recommend/RecommendationService.java：query 67、collectRows 173、exactFromDaily 216、证据优先396、v4FromTable 436、toRecord 681。
- src/main/java/ficc/recommend/store/SnapshotStore.java：表来源65、快照93、v4Results193、exactMetrics260、成交证据403/452、报价证据479/528。
- src/main/java/ficc/recommend/batch/DailyAggregateBuilder.java：日聚合报价输入213附近。
- deployment/README.zh-CN.md:123：外部调度说明。
- 本机main iteration1/cgws-ficc-saletrading-quotesvr/src/main/java/ficc/quote/DailyQuoteHistoryMigration.java：唯一键53、表与日期语义102—104。

本次没有改业务代码，也没有启动服务、执行压测或验证QA/生产部署。
