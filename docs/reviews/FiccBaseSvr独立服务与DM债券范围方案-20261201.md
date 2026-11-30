# FiccBaseSvr独立服务与DM债券范围方案

日期：2026-12-01。状态：设计建议，待用户确认实施。当前仅核对源码和已有字段调查，没有改产品、连接配置、数据库或运行服务，也没有执行本方案的端到端验收。

## 1 建议结论

建议采用独立服务`FiccBaseSvr`：以DM的`onshore_bond_filter`定义FICC当前债券范围，以DM其他明细补齐该范围内的资料，IBOR继续提供债券库归属。取消本服务对STC债券资料库的读取和生成任务；原STC BaseSvr保持不变。

这比“复制整个STC BaseSvr，再把写表地址换成FICC库”更符合只服务FICC的目标。但“DM定义债券范围”和“只读DM一张表就能供给全部字段”是两件事；后者目前不能保证。

用户最新方向替代此前讨论的复制`stc_tbook_bonds`、标签和系统操作日志表方案。独立FICC存储只保存本服务实际需要的同步状态，不复制STC通用资料平台。

## 2 两种可选设计

| 项目 | 精简服务但保留STC债券范围 | 推荐：DM筛选表定义债券范围 |
|---|---|---|
| 认可哪些债券 | STC债券列表，再关联DM | `onshore_bond_filter`的存续有效券 |
| 与Core的关系 | Core能筛到的券可能不在Base资料中 | 两者使用相同范围来源、有效条件和券码规则 |
| 日期、名称、发行人 | 延续STC映射，迁移较小 | 需要完成DM字段映射，不能照搬STC主体代码 |
| 数据连接 | STC只读、DM只读、IBOR只读、FICC自有存储 | DM只读、IBOR只读、FICC自有存储 |
| 旧STC重建任务 | 精简后可以删除，但仍依赖STC输入 | 本服务完全不需要这些任务及生成表 |
| 风险 | 保留两套券范围和来源差异 | DM更新延迟、范围变化及未完成字段映射必须验证 |
| 适用性 | 短期过渡 | 更适合用户提出的长期独立设计 |

同源不等于同一时刻：Core、Quote、Notification和FiccBaseSvr分别刷新，仍需验证刷新窗口内的表现，不能声称来源相同就天然跨进程同步。

## 3 当前源码事实

源码根目录：

- Base：`D:/workspace/greatewall/ficc/stc-cczq/cgws-app-salestrading-basesvr`，本地可见提交`33f37ac`。QA已报告Base `26c25ca/#10`中证估值修复，实施前需要其源码或可审查差异，不能用本地旧文件覆盖。
- 后端：`D:/workspace/greatewall/ficc/ficc/.tmp/qa-source-mail-20261117/backend`，分支`codex/qa-return-20261125`；地区同源产品提交`48330d76`。以下Core路径位于`iteration1/cgws-ficc-saletrading-bondsearch-core/src/main/java/ficc/bondsearch/`。
- 客户端：`D:/workspace/greatewall/ficc/ficc/colleague_20261029/stc-client`，采用同事`766539d5f`基线，客户端只审查和测试，不在本任务修改。

关键证据：

1. Core `load/OnshoreFilterTableLoader.java:58,318`使用`expired = 0 and deleted = 0`。`load/BondSnapshotBuilder.java:56`之后跳过空券码，同一`bondCode`只保留首条。不能把原表行数直接当债券数；重复券码的值冲突须核查，不能另造与Core不同的选择规则。
2. Core `load/OnshoreRowAssembler.java`读取`bond_code/bond_short_name/com_uni_code/com_short_name`；`remainingYears`为`remaining_tenor_day / 365.0`。含权码明确为`0=含权、1=不含权、2=永续`，并结合条款字段映射，不是布尔1表示含权。
3. 当前Base `src/main/java/sc/app/stc/base/ficc/FiccReferenceService.java`的`refresh()`先读DM，再从`CommonDataManager.copyReferenceBondRows()`取STC债券作为主循环。DM有而STC没有的券不会由这个主循环产生。发行人还查默认STC库`institution/p_issuer_info`；中证隐含评级还读取STC缓存。这些都要替换，不能只改一条SQL后宣称无STC依赖。
4. 当前`FiccReferenceService`的DM中债/中证明细加载、IBOR债券库、`BondReferenceSnapshot`分页/增量/删除与`ReferenceCheckpointStore`可作为保留基础；代码迁移须保持现有协议和失败行为。

## 4 DM如何供给资料

| 业务资料 | 推荐来源及处理 | 实施前必须核实 |
|---|---|---|
| 债券范围、代码、简称 | 有效`onshore_bond_filter`行，以完整市场券码为键 | 空码/重码、跨市场映射、实际可报价券覆盖；不得去掉市场后缀合并不同券码 |
| 发行人 | 同表`com_uni_code/com_short_name`及DM主体目录补全称 | 现有STC `Issuer_Code`与DM主体码不同，已保存发行人筛选不能直接换码后失效；全称目录列和关联规则待QA核对 |
| 含权、永续、分类、地区等 | 同Core的DM列、辅助目录和映射定义 | 不写第二份易漂移的枚举；当前Core的公共接口不因本设计修改。需要共享新的装配入口时另行提出范围 |
| 数值剩余期限 | 按Core的DM日数和换年规则供给对应概念 | 不能继续一边STC日期现算、一边DM日数；确认日数所代表的到期/行权含义及更新时点 |
| 到期日、行权日、两段期限 | DM日期字段及必要的`bond_option`事件 | 已有字典包含多个到期/事件日期，不可凭名称取最大日期。下一有效行权事件、调整日、永续必须有选行规则；`showTenor`不能仅用一个剩余年数替代 |
| 中债/中证估值 | 保留已接入DM的明细装载器和现有口径 | 保留QA #10修复；不能为减少表数改用宽表`cb_ytm`替代推荐行权估值，或丢估值日/净价/全价 |
| 评级 | DM原文评级和对应DM目录 | Base显示原文与Core粗分档不是同一含义；本次改范围不顺带把BBB等原文缩成“其他”。STC中证隐含评级读取必须替换为核实过的DM来源 |
| 票息、规模 | 延续已实现的DM当前票息、发行及剩余规模 | 不换成发行票息，不擅自换规模单位；字典标记废弃的规模列维护情况仍需核查 |
| 债券库归属 | IBOR | 保留业务权威来源，DM债券资料独立不代表删除IBOR |

依据还包括[11月29日逐字段评估](FICC资料来源一致性评估与下轮需求-20261129.md)和[实际实施状态](FICC资料一致性实施与验收状态-20261129.md)。这些调查识别的日期、名称和评级缺口不能因换服务名而视为已解决。

所有补充查询由宽表债券集合限定，使用左侧保留语义：缺估值或评级不应导致整只券消失。真实缺失保持缺失，不补STC，不使用模拟数据；若字段影响必要业务，则明确报告业务不可用原因。

## 5 运行与存储设计

```mermaid
flowchart LR
  DM[DM筛选表及资料明细] --> F[FiccBaseSvr]
  DM --> C[BondSearch Core 进程内筛选]
  I[IBOR债券库] --> F
  F <--> DB[FICC自有同步状态表]
  F --> Q[QuoteSvr / NotificationSvr]
  F --> G[Gateway]
  G --> U[FICC客户端]
  S[原STC BaseSvr] --> L[原STC调用方]
```

FICC库保存独立命名空间的`ficc_reference_checkpoint/ficc_reference_change`等同步状态，连接显式指向FICC库，DM和IBOR只读。当前检查点保存版本/指纹/删除状态，不保存完整资料载荷；本轮简单方案不增加另一份债券主表，启动时重新从DM装载。若之后需要快速离线恢复完整资料，再评估持久化载荷；不能把现有检查点误当已具备该功能。

保留全量首次同步、版本增量、分页固定版本和删除通知。完整装配成功后统一发布，刷新失败保留上一完整版本并报告过期状态；首次加载失败不报告READY。上线切换采用新的同步命名空间，客户端正确完成全量刷新。

不能仅用有效行`max(update_time_id)`跳过所有更新：删除/到期会离开该集合，估值明细和IBOR也有独立变化。第一版可保留受控批量刷新和内容差分输出，后续有完整变更水位及删除捕获证据再做源端增量。对外增量同步不等于数据库增量读取。本轮没有测量启动性能，不给出耗时承诺。

从新服务启动链移除旧STC `BaseStream/CommonDataManager`整套初始化、生成`stc_tbook_bonds`的Cron、标签/通用信息表构建、`SecurityID.csv`导出、无FICC消费者的旧RPC和推送。保留FICC所需的分页、指纹、删除、错误传播、就绪状态和高可用基础设施。删除范围限新服务，不删除同事共享库公共API或修改旧STC服务。

## 6 配置及源码修改位置

以下是拟改清单，尚未执行：

| 位置 | 调整 |
|---|---|
| Base `src/main/java/BaseSvr.java`及新FICC启动入口 | 使用`FiccBaseSvr`注册名和独立启动流，不启动STC任务 |
| Base `src/main/java/sc/app/stc/base/ficc/FiccReferenceService.java`、`BondReferencePolicy.java` | DM集合驱动、DM字段映射、移除STC发行人及隐含评级读取；保持消息字段和类型 |
| Base `control/BaseSvr.ini`、`control/BaseSvr/`，源码运行配置、`pom.xml`和`deployment/bin/start` | 配套新服务目录/主类/资源、独立日志和状态路径；必要旧文件仅用于旧产品 |
| Base `salt-formula/`、`Jenkinsfile`、`deployment/local/Update-ServiceControl.ps1` | 自动生成新部署，不执行旧脚本中删除FiccBaseSvr的逆迁移；不停止或覆盖旧BaseSvr |
| 共享`$ATS_ROOT/control/ATSConfig.ini`、`DBPoolConfig.ini` | 保留旧注册，加入新注册和FICC存储映射；不能只把全局默认DB连接改掉 |
| Quote/Notification `config/adapters.properties`及各自Salt配置 | `base.mode=ficc`保留，`base.serverKey=SERVER.FiccBaseSvr` |
| Common `ficc/common/client/FiccBaseDataClient.java`、`AdapterFactory.java` | FICC目标默认及诊断名同步新服务，旧STC适配器目标不变 |
| 同事客户端 `STC.SalesTrading.Plugin/Gateway/GatewayTopics.cs` | 目前`ficc.reference.*`硬编码BaseSvr；同事改为新服务或读取配置。已有`Ficc.BaseService`配置不能证明当前路由已使用 |
| 同事客户端 `Shared/Reference/ReferenceSyncService.cs` | 配合命名空间切换，旧同日enrichment不得覆盖新资料；缓存/页面由同事验收 |

`ficc.reference.sync`主题和已有载荷结构保留；`ficc.base.get`仍由QuoteSvr提供。不要给整套STC客户端所有Base调用统一改名。

## 7 范围变化与验收

DM有、STC无的有效券会成为FICC可识别券；STC有、DM范围外的券不再属于当前资料范围。这是实际行为变化，切换前需取得两集合差异，特别检查已有ACTIVE报价和未确认报价。不能在资料消失时悄悄隐藏或自动撤销这些报价；如何处理须先由业务确认。

历史报价及其保存的资料不随当前债券集合删除。历史查询显示旧保存值，历史筛选继续遵守既有“当前资料筛选”约定，二者时间含义不同。

独立FiccBaseSvr不等于整个FICC产品已经完全摆脱STC：本机Parser仍有旧BaseSvr债券/日历调用，客户端详情久期及行情缓存仍有宿主调用；本轮未定位到可审查的CalSvr完整源码。若目标扩大到解析/计算/整个客户端都不读STC资料，需要单独纳入这些消费者，不以此次服务拆分冒充完成。

实施验收至少包括：

1. 真实DM与Core、FiccBaseSvr券码集合比对，空码/重码/跨市场及新增/到期/删除覆盖；辅助资料缺失不能改变集合。
2. 名称、主体ID、含权、期限、估值和评级从DM→新服务响应→Quote/Notification→同事客户端缓存/页面逐字段核对，不手工补下游数据。
3. 原STC与新FICC同时注册，各自请求/推送不串路由；停止任一方不错误切到另一方；原库没有新FICC写入。
4. 首次、无变化、变化、删除、重启、版本过期分页、上游失败及恢复；已有历史可读、存量报价不无声丢失。
5. 真实源码Run/Debug与Jenkins渲染路径一致；记录普通功能请求和启动耗时，压力测试另获授权。

建议先完成DM日期/主体映射、QA最新Base源码及集合差异核对，再进入实现。无需先修改Core查询接口，也不改客户端源码；需要同事配套的路由/缓存事项必须同步，未验项不能称为透明兼容或全部通过。
