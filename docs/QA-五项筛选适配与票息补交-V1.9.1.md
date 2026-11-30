# V1.9.1 五项筛选适配与票息补交（候选源码）

前序发布为V1.9.0（163邮件UID1321041277），后端产品源码前序为V1.8.12/9d75f516。包名统一为`cgws-salestrading-backend-V1.9.1-20261130.zip`。本包不代表全平台累计源码；组件、父提交、目标提交及哈希以manifest为准。

## 本次修改

1. Common `BondScopeFiltering`：只对交给Core的数值IN条件生成同字段多个EQ。Core已有同字段OR、不同字段AND，因此`issueYear IN [2022,2025]`仍只匹配这两个年份，不扩大为区间。保持客户端请求、已保存筛选分组、报价字段和remainingYears本地处理不变。数值字符串和JSON数字均支持，空集合仍报参数错误。其他数值债券字段共享修复。
2. QuoteSvr/NotificationSvr的源码启动配置及Salt配置同时增加`map.ncdType.999=OTHER`。DM字典999是其他存单，1001是非存单；空值/1001不归OTHER。使用Core现有配置扩展，不改Core代码。
3. Quote组件新增真实Core执行器回归；Python无界面套件新增`five-filters`场景。测试从DM与真实Base选券，覆盖报价查询、历史、报价视图、行情FULL/BEST、提醒查询/视图；不造基础资料，不修改客户端。
4. 补交此前未发送的BaseSvr票息修改33f37ac（父提交以manifest为准）：FICC投影couponRate改取DM `latest_coupon_rate`，包括零值/缺失语义与SQL/兼容测试。此项不是本轮新写，也不是中证跨市场估值修复。

## 五项状态

| 条件 | 本机结论 | QA待核查 |
|---|---|---|
| 发行年份issueYear | 已修正数值IN执行缺口；真实不同年份/单值/多值/空结果通过 | QA部署后的同值EQ与IN对照 |
| NCD类型ncdType | 国有既有映射在本机正常；其他999已补齐，真实正反例通过 | 原截图国有空列表的实际条件、版本及可见报价 |
| 评级展望ratingOutlook | 原接口可用，真实STABLE样本与缺失排除通过 | 正面/负面/观察档真实样本与最新明细选择 |
| 地区编码region/city/district | 六位行政码、单市/多市、区县真实过滤通过 | 分别核对region/city/district行政码条件与regionCategory地区分类，不能混用；控件调整由同事处理 |
| municipalLevel | 现有映射可用，真实City/District/Other通过 | Province/Park现场样本；Other是否须同时限定城投 |

没有为了凑齐五项而改动已正常的三项实现。地区分类GOOD等不等于行政区划码；不把内部uni_code作为行政码传入。

## 实际验证与限制

- 修复前对旧Common运行新增组件回归：4项中3失败；更新Common后4项通过。
- Common：169项，168通过、1跳过。Notification：12项，6通过、6跳过。Quote专项7项通过，包含Core桥接、配置一致性及历史条件。
- Quote完整测试曾因既有RequestParserTest外部连接等待触发fork超时，不能称完整套件通过；没有修改该测试或Parser逻辑。Python现有13项通过。
- 最终真实网关场景236项检查通过，六只真实DM/Base债券，包含发行年份2021/2022/2025、国有/其他存单、稳定展望、省市区、City/District/Other城投层级及票息数值IN。
- 专门核对信用行情板块包含NCD，而叠加显式productType=CREDIT后排除NCD；FULL和BEST均通过。不能据此认定QA截图根因已解决。
- 先前两轮有效接口运行195/232项均通过；最后一轮补信用板块精确场景。中途登录离线、最新NCD样本不在Base的失败轮保留记录，未造报价。运行结束清理测试报价、关闭视图、恢复提醒偏好；独立数据库核对以cleanup证据为准。
- Base票息沿用此前58组件/SQL和62真实接口检查证据。本轮未重新实施票息代码；客户端旧估值缓存可能覆盖新资料的依赖未解决，不能称页面验收完成。
- 无UI测试、无QA现场回归、无压力测试；本包是供合并排查与回归的候选，不是已验收发布。未改前端、未推产品Git分支、未部署生产。

## 合并与部署

- 本机后端基线9d75f516含V1.8.12；用户截图仅确认QuoteSvr至V1.8.9，不确认Common/Core/Notification部署。请先回传实际各组件版本。不能将本机整个Core覆盖QA184a10c；本包无Core源码变更。
- Common只合并BondScopeFiltering的条件适配及测试；Quote/Notification配置通过现有Jenkins/Salt自动生成，源码Run/Debug配置同步保留。部署两个服务时均需使用更新的Common JAR，检查javalib不存在多个Common版本。
- BaseSvr请在QA的26c25ca（中证跨市场修复）上方法级合并票息patch，保留DmValuationLoader修复及QA其他变更。不要把旧分支完整文件覆盖QA新版本。若出现冲突，回传冲突和当前文件再审查；本机尚未收到26c25ca源码，不能声称试应用到该提交通过。
- 无数据库迁移。本包不包含凭据、运行日志、JAR或客户端/插件源码。源码增量附最终文件供核对，不等于推荐整文件覆盖。
- V1.8.11的QT匹配清空、V1.8.12地区/期限和V1.9.0文本初版此前均有发送回执，当前合并/部署状态仍待核实；本包不重复当作新改动。后续文本实验用户已暂停QA交付，继续排除并保留台账；ownerUserName、发行人别名等未实施方案仍未关闭。

## 运行专项

在无界面测试目录准备现有连接配置后：

```text
python bond_category_regression.py --config config.local.json --scenario five-filters --report five-filter-report.json --state five-filter-state.json
```

每次使用新的state/report路径。只读DM，允许通过API创建临时报价；测试结束自动refer/delete并恢复提醒偏好。没有真实样本的分档明确记缺口，不用模拟数据替代。请同时执行附件《五项筛选现场核查》并回邮真实请求、DM原值、Core命中及最终报价数。
