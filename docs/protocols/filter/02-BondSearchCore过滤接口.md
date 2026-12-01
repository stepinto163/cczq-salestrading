# BondSearch Core过滤接口

核对日期：2026-12-01。适用于本机已交付的 V1.10.2 后端源码，不代表 QA 当前部署已验收。后端提交 `26fe79b2`，新 FiccBaseSvr `c6b62d5`；客户端唯一基线 `colleague_20261029/stc-client`，提交 `fb9cbf8d6`（同事来源 `766539d5f`）。

本轮只更新协议文档，不修改客户端、服务或 Core 业务代码。目录来自当前 Common `FilterFields.catalog()` 的 **85 字段**，Core 注册 **60 字段**。字段出现在目录、客户端可选择和源数据能产生值是三件不同的事。源码出处和逐字段差异见[三层对照](03-过滤协议逐字段对照.md)。

## 1 FICC实际使用的Java入口

```text
客户端 filter
  → QuoteSvr 或 NotificationSvr
  → ReferenceData.prepareFilter / prepareMarketBoardFilter
  → BondScopeFiltering：拆分债券条件与报价条件
  → BondSearchHost.matchBondScope(Filter)
  → BondSearchEngine.matchIds(Filter)
  → Set<String> 券代码
  → 与报价权限、状态、归属及动态条件求交
```

Core内嵌在两个服务中，各自加载DM快照。不是每次过滤请求去网络调用独立BondSearchSvr。Core不负责报价数量、归属人、CRM对手、用户权限、报价状态或报价历史。

| Java方法 | 入参/返回 | 用途与限制 |
| --- | --- | --- |
| BondSearchHost.matchBondScope(Filter) | Filter → Set<String> | FICC主链；宿主未就绪返回1009 |
| BondSearchEngine.matchIds(Filter) | Filter → Set<String> | 全量命中券代码，不分页；入口调用Common校验 |
| BondSearchEngine.search(Filter, sortField, sortOrder, offset, limit) | BondSearchResult | 结果为BondRow[]、total、tookMs、offset、limit |
| BondSearchEngine.search(Filter, BitSet scope, …) | 同上 | scope属于当前快照内部ordinal，不跨版本保存 |
| BondSearchEngine.count(Filter) | int | 命中债券数，不是报价条数 |
| BondSearchEngine.facet(Filter, [scope,] groupFields) | Map<字段,Map<值,数量>> | 只支持ENUM；缺失计_missing，多标签分别计数 |
| BondSnapshot.regionTree(Filter, scope, includeEmpty) | JSONArray | 省市区树，count是券数；includeEmpty=true含零节点 |
| BondSearchHost.regionDirectory() | JSONArray | 当前集成新增的内部目录入口；未给前端新增树协议 |
| BondSearchEngine.snapshot()/reload(next) | 快照获取/原子替换 | reload拒绝空快照；不保证多个独立方法调用跨刷新仍同版本 |

search/count/facet等较底层入口不能依赖外层网络校验一定已做；调用方须先校验Filter。match返回的BitSet是线程临时数据，需要保留时clone，不跨查询复用。未注册字段在Core执行中没有命中，不会自动回退报价逻辑。

## 2 Filter和执行操作符

复用Common的Filter/FilterCondition；Core实际只消费market和conditions。watchlistIds/filterGroupIds、报价条件必须由FICC处理后转成范围，直接传给裸引擎不会替你完成业务权限。

| Core索引类型 | 执行支持 | 细节 |
| --- | --- | --- |
| ENUM | EQ、IN、EXISTS | 倒排精确匹配；不执行CONTAINS，即使Common误接受 |
| BOOL | EQ、EXISTS | bitmap；值加载时已具体化；通常缺失false |
| RANGE | EQ、GT、GTE、LT、LTE、BETWEEN、EXISTS | double；缺失NaN；**没有原生IN分支** |
| TEXT | EQ、IN、CONTAINS、EXISTS | EQ/IN文本全等；CONTAINS不区分大小写子串 |

同字段OR、跨字段AND，BETWEEN闭区间。当前FICC适配层把数值IN拆成同字段多个EQ，才保持精确集合语义；不能把[2022,2025]转换成2022至2025整段范围。

Core内部market可存RATE/CREDIT/NCD，当前FICC Common顶层market校验只允许RATE/CREDIT；通过此集成版matchIds直接传market=NCD也会被校验拒绝。用productType EQ NCD表达存单，不把上游原版契约等同当前集成边界。

## 3 装载来源与生效时间

主表是DM onshore_bond_filter（deleted=0、expired=0）；省市关联com_basic/area_info，评级展望来自bond_rating最新记录，中证隐含评级来自年度历史分片。数据装配、规范码映射、索引构建在快照加载时完成。

当前宿主默认每日07:30刷新，可由bondsearch.refreshHour/minute覆盖；启动也会加载。DM水位监听是观测，不自动保证每次水位变化就重载。不能把FiccBaseSvr周期刷新等同Core筛选快照即时刷新。

流动性配置由QuoteSvr/NotificationSvr adapters.properties提供：

```properties
liquidity.grade.bands=S:90:100,A:70:90,B:50:70,C:25:50,D:0:25
map.ncdType.999=OTHER
```

实现是各档闭区间、按配置顺序命中首档。因此当前有效边界是S=[90,100]、A=[70,90)、B=[50,70)、C=[25,50)、D=[0,25)。不是旧示例A到89的写法；不要改变配置顺序后仍假设边界不变。没有配置时grade为空，liquidityScore数值仍可用。

termBucket配置：Y0_1=[0,1)、Y1_3=[1,3)、Y3_5=[3,5)、Y5_7=[5,7)、Y7_10=[7,10)、Y10_15=[10,15)、Y15_20=[15,20)、Y20_25=[20,25)、Y25_30=[25,30]、Y30P有效为(30,+∞)。原配置末档写[30,+)，30先命中前一档。它与客户端3M/6M等期限按钮不同。

## 4 全部60个Core字段

以下列出实际注册和实际DM来源。API允许值列表见前后端协议；规范值能否由当前源映射产生，不能仅看候选列表。

| 字段 | 索引类型 | 执行操作符 | 当前来源/派生 |
| --- | --- | --- | --- |
| market | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bond_filter_type→productType；RATE/CREDIT/NCD |
| bondSubtype | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bond_filter_type，规范码映射 |
| productType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bond_filter_type，规范码映射 |
| ncdType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.ncd_type |
| hotTags | ENUM | EQ / IN / EXISTS | hottags.<列>=标签配置；对应源列值为1的标签集合 |
| listingStatus | ENUM | EQ / IN / EXISTS | onshore_bond_filter.listed_status |
| issueMethod | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bond_offering_type |
| listedMarket | ENUM | EQ / IN / EXISTS | onshore_bond_filter.second_market |
| marketMakerTags | ENUM | EQ / IN / EXISTS | onshore_bond_filter.market_maker |
| isPreListing | BOOL | EQ / EXISTS | onshore_bond_filter.issue_status，比较码值 |
| bankType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bank_type |
| industry | ENUM | EQ / IN / EXISTS | onshore_bond_filter.indu_level1_code |
| ownershipType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.business_filter_nature |
| guaranteeType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.guaranteed_status |
| issuerRating | ENUM | EQ / IN / EXISTS | onshore_bond_filter.com_ext_rating_filter_mapping |
| issuerCbrRating | ENUM | EQ / IN / EXISTS | onshore_bond_filter.cbr_com_rating_mapping |
| bondCbrRating | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bond_implied_rating文本，AA(2)→AA2 |
| yyRating | ENUM | EQ / IN / EXISTS | onshore_bond_filter.com_yy_rating_v2_mapping |
| csiRating | ENUM | EQ / IN / EXISTS | bond_implied_ratings_hist_<年>按bond_uni_code取最新评级 |
| ratingOutlook | ENUM | EQ / IN / EXISTS | bond_rating最新rating_outlook（同bond_uni_code）；规范码映射 |
| bondRating | ENUM | EQ / IN / EXISTS | onshore_bond_filter.bond_ext_rating_filter_mapping |
| issuerType | ENUM | EQ / IN / EXISTS | 券种→银行类型/标签→保险/券商/其他金融→企业，优先级派生 |
| issuerId | ENUM | EQ / IN / EXISTS | onshore_bond_filter.com_uni_code转文本；0→空 |
| couponFrequency | ENUM | EQ / IN / EXISTS | onshore_bond_filter.interest_payment_frequency |
| repaymentType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.prepayment_status |
| optionType | ENUM | EQ / IN / EXISTS | embedded_option + put_option_status + redeem_status派生 |
| couponType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.coupon_rate_v3_filter_type |
| rateIndex | ENUM | EQ / IN / EXISTS | onshore_bond_filter.coupon_rate_v3_filter_type |
| perpetualType | ENUM | EQ / IN / EXISTS | isPerpetual、isMunicipal、bankType、hotTags组合派生 |
| localGovernmentType | ENUM | EQ / IN / EXISTS | onshore_bond_filter.local_bond_type |
| municipalLevel | ENUM | EQ / IN / EXISTS | onshore_bond_filter.udic_administrative_region |
| regionalRating | ENUM | EQ / IN / EXISTS | onshore_bond_filter.area_level |
| region | ENUM | EQ / IN / EXISTS | com_uni_code→com_basic.province_uni_code→area_info行政码 |
| city | ENUM | EQ / IN / EXISTS | com_uni_code→com_basic.city_uni_code→area_info行政码 |
| district | ENUM | EQ / IN / EXISTS | onshore_bond_filter.district_uni_code→area_info行政码 |
| regionCode | ENUM | EQ / IN / EXISTS | 复制region（省级行政码） |
| localGovernmentRegion | ENUM | EQ / IN / EXISTS | 仅bondSubtype=LGB复制region，否则缺失 |
| localGovernmentUse | ENUM | EQ / IN / EXISTS | onshore_bond_filter.fund_use_type |
| keyProvince | ENUM | EQ / IN / EXISTS | 发行人province_uni_code + keyprovince.uni.codes名单 |
| regionCategory | ENUM | EQ / IN / EXISTS | 发行人省市行政码 + regioncategory.rules；市优先；兵团另有规则 |
| termBucket | ENUM | EQ / IN / EXISTS | remainingYears + term.bucket.bands派生 |
| liquidityGrade | ENUM | EQ / IN / EXISTS | liquidity_score + liquidity.grade.bands派生 |
| isPerpetual | BOOL | EQ / EXISTS | onshore_bond_filter.perpetual_status，比较码值 |
| isSubordinated | BOOL | EQ / EXISTS | onshore_bond_filter.subordinated_status，比较码值 |
| hasExerciseOption | BOOL | EQ / EXISTS | embedded_option：0=true，1/2=false；缺失false |
| isTaxExempt | BOOL | EQ / EXISTS | onshore_bond_filter.tax_free_status，比较码值 |
| isMunicipal | BOOL | EQ / EXISTS | onshore_bond_filter.udic_status，比较码值 |
| isCrossMarket | BOOL | EQ / EXISTS | onshore_bond_filter.cross_market_status，比较码值 |
| isMortgage | BOOL | EQ / EXISTS | onshore_bond_filter.pledge_status，比较码值 |
| remainingYears | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.remaining_tenor_day / 365 |
| issueYear | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.bond_iss_year |
| couponRate | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.latest_coupon_rate |
| valuationYield | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.cb_ytm |
| valuationCleanPrice | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.cb_net_price |
| csiValuationYield | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.cs_ytm |
| outstandingAmount | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.bond_balance |
| liquidityScore | RANGE | EQ / GT / GTE / LT / LTE / BETWEEN / EXISTS | onshore_bond_filter.liquidity_score |
| issuerName | TEXT | EQ / IN / CONTAINS / EXISTS | 本机集成版：onshore_bond_filter.com_short_name |
| guarantorName | TEXT | EQ / IN / CONTAINS / EXISTS | onshore_bond_filter.guarantor_full_name；占位符→空 |
| searchText | TEXT | EQ / IN / CONTAINS / EXISTS | Core文本：券码、券简称、发行人简称拼接 |

## 5 映射重要规则

- 评级展望：1→POSITIVE、2→STABLE、3→NEGATIVE、4/5/6→WATCH，7/8不映射。
- NCD：2国有、3股份、4城商、5农商、8外资；服务覆盖999→OTHER。1001非存单不当其他。
- 含权：embedded_option=0才是含权；1不含权；2永续但hasExerciseOption=false，isPerpetual另读perpetual_status。含权+回售/赎回派生PUT/CAL/CNP，条款不明保留空；NON来自1/2。不产生ETS/ASS/DCN/CNV。
- 地区：传六位行政码字符串，不传area_uni_code内部关联键。region/city来自发行人属地，district来自宽表；直辖市可出现0000整市码，使用Core目录原码。
- municipalLevel只做映射；“Other必须是城投”是FICC层额外限制，不是Core默认规则。
- issuerId是精确分类；当前issuerName为简称。QA原版全称能力未整体采用，不能在当前接口说明中承诺支持任意全称输入。
- issuerRating/bondRating用宽表分类映射，展示评级用Base原文。某个可选档位当前无映射值不等于过滤算法坏；未知/未提供数据不能用STC补造。
- 布尔一般NULL→false，但isPreListing表达issue_status==0，NULL先转0后得到true，这是当前实现例外。不可把EXISTS=false当DM原字段空值查询。

## 6 网络包装与QA原版的差别

本机集成BondSearchService保留query/catalog/facet包装；不是FICC过滤主链。query/facet可通过QuoteSvr hitset求报价范围，当前FICC内嵌路径不走这个网络回调。

| 包装topic | 参数摘要 | 返回摘要 | 当前集成状态 |
| --- | --- | --- | --- |
| ficc.bondsearch.query | criteria或filter、sortField/sortOrder、limit/cursor | bonds、total、tookMs、offset、limit、watermark、nextCursor | 源码保留，默认limit50/max500；不是客户端默认过滤入口 |
| ficc.bondsearch.catalog | requestId | fields、dictionaries | 源码保留；Common目录不等于全部Core执行支持 |
| ficc.bondsearch.facet | criteria/filter、groupFields | facets、watermark | 源码保留；只计债券 |
| ficc.bondsearch.ids | criteria/filter | 命中券ID集合及元信息 | QA原版184a10c有，本机未整合此网络topic |
| ficc.bondsearch.regionTree | criteria/filter、includeEmpty | nodes、watermark | QA原版有；本机只采用内部目录能力 |
| ficc.bondsearch.similar | bondCode、criteria/filter、分页排序 | 同业地方债结果 | QA原版有，本机未采用；不属于已承诺FICC过滤协议 |

criteria是Core网络包装的便利格式，不是quote.query/history.search的新增参数：标量通常EQ，文本searchText/issuerName/guarantorName默认CONTAINS；数组IN；{min,max}→BETWEEN；单边→GTE/LTE；{contains}或{exists}显式转换。

注意CriteriaSupport.merge虽然旧注释写“AND”，实际只是把criteria与filter.conditions拼接，同字段仍OR；还只复制advanced.market，没有保留其watchlistIds/filterGroupIds。不要依靠该便利入口表达跨组复杂逻辑；FICC客户端继续发明确filter。

排序：默认bondCode；sortOrder=desc时降序；空值升序靠前、降序靠后，等值按快照ordinal。低层offset/limit非负截断；网络层默认50、上限500，nextCursor回传到cursor，快照水位变更后重查第一页。无Core推送订阅协议。
