# 全视图统计（V1.10.29 候选，未完成端到端验收）

## 变更与接口

用户确认先提供 `twoSidedCount`，不提供表示可直接成交券数的 `pairCount`。后端在权限、筛选、状态范围确定后，统计整个视图，再分页。各用户/各视图独立，不使用未过滤的全局行情统计。

涉及 Common、QuoteSvr、NotificationSvr。客户端源码不改、不交付，由同事接入。

`ficc.price.view.open/query`、`ficc.notification.view.open/query` 返回：

```json
{
  "view": {
    "viewId": "example",
    "totalCount": 123,
    "summary": {"bidCount": 80, "ofrCount": 43, "twoSidedCount": 12}
  }
}
```

以上数字仅为协议示例。订阅 `ficc.price.report.<sid>` / `ficc.notification.report.<sid>` 的快照及更新，均在 `views[]` 对应视图中带 `summary`。这是绝对值，不是增量差额；随该消息的 `streamId/sequence` 使用。丢序按原协议重新获取快照。即使当前页 `upsertIds/removeIds` 为空，也必须处理统计更新。

| 页面 | totalCount | bidCount / ofrCount | twoSidedCount |
|---|---|---|---|
| 行情全部（FULL、rowShape=QUOTE） | 全量命中报价条数 | 按报价方向计行数 | 同一券同时有买、卖报价，按securityId去重 |
| 行情最优（BEST，价格簿） | 全量命中价格簿行数 | 各侧有可显示价格的行数，多个档位不重复累计 | 全量结果中两侧都有价格的券数 |
| 报价提醒 | 全量命中提醒行数 | 按提醒快照投影的买、卖价格列计行数；不取全场最优价 | 命中提醒的显示方向中同时存在买、卖两侧的券数；同券多条提醒只计一券 |

报价管理、历史查询、成交判定不在本次范围。`bidCount+ofrCount` 在价格簿/提醒中可能大于 `totalCount`，因为一行可有两侧。空结果三个字段为0；空价格不冒充0，数值0是有效价格。提醒沿用FICC客户端：优先reason指定的本人/对手快照，其余按更新时间，每侧取第一条。

## 实现及性能边界

- Common新增协议DTO和内存统计器，仅存匹配行的券编码/方向贡献、每券双侧引用数；删除、换券、方向变化同步扣减；不保留额外报价对象。
- Quote逐笔行情沿用已有按券增量更新，统计更新与该券成员替换同行；翻页不重算全量统计；页外方向变化可独立触发推送。
- 最优行情沿用已有受影响券更新。提醒沿用现有全量select/哈希比较循环同时统计，不新增查询或第二次遍历；移除viewResult中重复select以保持统计/总数同一状态。没有声称已优化提醒原有全量选择成本。
- 不增加DB、文件、外部调用、同步日志、全局锁或队列；现有串行视图所有权不变。没有压测或HA改动。

## 合并与依赖

- 前序发布V1.10.28为工具；产品依赖V1.10.22 + V1.10.24 + V1.10.26。此次仅三个组件增量，不是所有服务累计完整源码。
- 本机源基线 `af3e8b4d`，分支 `codex/view-summary-20261208`。QA V26回邮确认Quote分支 `rel_1.0.0` 合并 `7231deb4134af74a70130c83c512a91b46ebe41d`；与本机历史不同，必须先校验补丁旧blob，禁止整个目录覆盖QA。
- 每组件在自己的仓库根目录先 `git apply --check --ignore-space-change change.patch`；若冲突核对QA新增修改。补丁新增文件不能遗漏；changed-files仅供核对，不用于整目录覆盖。
- 先构建/发布新Common依赖，再重新构建Quote、Notification；两个服务携带本次Common。无配置、数据库迁移、Core或前端源码变化。
- **已知独立阻塞**：QA回邮UID1321041371指出V26部署jar漏`004-crm-institution-match-failures.sql`，QA仅对运行产物补资源。该打包链路问题未在本次统计任务中修复；禁止用此次源码覆盖其运行兜底后直接宣称可部署。构建新Quote jar必须核实根目录存在此SQL，并通过CRM_FAILURE_SCHEMA启动；未解决前保持候选状态。QA真实唯一/歧义CRM样本等前序未验项仍保留。
- 同事客户端改动要求：增加summary DTO，open/query读取，订阅处理summary-only delta；总数用view.totalCount；旧后端缺summary时只能明确采用当前页统计；twoSidedCount展示“双边券数”。原Bid>=Ofr的“对价”不得绑定到这个字段。

## 实际验证

本机：26项Java组件/隔离PG测试通过，0失败、0跳过；包含协议往返、视图分页、侧向筛选、页外仅统计变化、重复方向、移除/换券、提醒优先快照、空价格、跨日释放/重建及原有追平测试。增量Python统计预期自测4项通过。小型夹具，不是压测，不是客户端端到端。

真实GW/UI未验：按已有脚本启动本机STC库失败；Windows保留端口范围55406—55505覆盖原数据库55433，PG报bind permission denied。未擅改系统保留端口、生产连接或既有服务端口。临时PG只监听127.0.0.1:35434，32MB shared_buffers，独立schema，已停止。

构建使用最新源码资源及临时本机测试POM，父POM/Core坐标使用已缓存0.1.0；产品POM保留原0.1.1依赖。第一次复制旧临时POM漏V26 SQL资源已纠正，测试初期本机连接权限/账号和夹具flag遗漏失败均已修正，不属于最终通过结果。正式QA依赖/Jenkins包未在本机验证。

## 增量Python及运行方法

随包 `tests/verify_view_summary.py`，复用已发送V1.10.25纯PythonGW和V27/V28工具基线，不重发整套测试。QA回邮UID1373确认工具基线d7d69bb已合并。Python3、既有requirements及本机配置保持原样；脚本不读业务数据库、不写报价、不输出口令或原始响应。

```bash
python verify_view_summary.py --self-test
python verify_view_summary.py --suite-dir /path/headless-tests \
  --config /path/test.local.json --account trader \
  --filter-file /path/small-filter.json --page-size 1 --max-rows 100 \
  --report summary-interface.json
```

filter-file内容为既有filter对象，建议选少量有双侧报价的券；可用 `--mode FULL|BEST|NOTIFICATION` 分别检查。默认服务器QuoteSvr/NotificationSvr，可通过参数替换。样本上限2000，超过或翻页时数据变化明确BLOCKED；不为通过测试扩大负载。空样本单独标记，不能证明非空/翻页业务已覆盖。

Java组件测试（随各组件源码）：Common的ViewSummaryTest/IncrementalViewPageTest/ProtocolCodecTest；Quote的MarketViewSummaryTest/ViewCatchupTest；Notification的NotificationViewSummaryTest/NotificationGroupFilterTest。Quote测试需要本机隔离PG环境变量FICC_TEST_PG_URL/FICC_TEST_PG_USER/FICC_TEST_PG_PASSWORD，自动创建并删除独立schema；禁止指向QA业务schema。先按正式POM构建安装Common，再各工程 `mvn -Dtest=对应测试类 test`。

QA还须验证：真实登录后多用户可见性；页外新增/撤销/换方向触发summary-only推送；关闭/重连/快照重建；提醒新增/已读/删除；前端接入后翻页统计不变和标签含义。脚本只读分页不替代这些操作。请回传组件合并提交、jar资源/Common版本、部署版本、接口报告及未覆盖项；本候选未完成端到端验收，不直接部署生产。
