# V1.10.5：省市区混选 geographyCode

## 使用方式与兼容性

保留现有 `filter.conditions` 结构，只增加字段 `geographyCode`。字段名没有尾随空格。不增加顶层 geography 对象，不修改客户端源码和 BondSearch Core。

```json
{
  "conditions": [
    {"field":"geographyCode","operator":"IN","value":["130000","140105"]},
    {"field":"issuerRating","operator":"EQ","value":"AAA"}
  ]
}
```

含义：（河北省 OR 山西省太原市小店区）AND 主体评级AAA。把这个对象放进既有请求的 `filter`；其余请求参数保持不变。

- `EQ` 接收单个六位编码字符串，`IN` 接收非空字符串数组。同字段多个条件仍为OR，不同字段仍为AND。
- 省、市、区县可同时选择；省包含其所属债券，市包含其所属债券，不要求区县字段有值。重复编码和父子重叠不重复返回报价。
- 编码与层级依据Core当前地区目录，不按字符串前缀猜测。直辖市编码若同时存在省/市目录，合并两种实际命中。
- 未知编码、数字型值、空数组以及CONTAINS/EXISTS/BETWEEN拒绝；清空选择时移除该条件。目录/筛选依赖未就绪明确报错，不忽略条件。
- 旧 `region/city/district` 的EQ/IN和跨字段AND不变；旧条件与geographyCode同时发送时也为AND。前端混选时只发一个geographyCode，不要同时把同一勾选再次拆成旧的三个字段，否则会取交集。
- 字典仍走既有 `ficc.quote.dictionary.query` / 行情字典接口；`filterFields` 新增geographyCode，operators为EQ/IN，enumValues合并Core同源目录。字段数由85变86，旧客户端不得要求固定字段数量。
- 查询报价、历史、行情全部/最优、报价提醒及保存筛选分组复用该语义。前端同事只需调整地区树条件组装；现有省/市/区字典结构不变。

## 服务端与Core关系

Common把混选按目录拆成最多三个同级IN查询，经原有BondSearch接口取得券集并求并集，再与其他条件券集相交。继续使用现有快照版本缓存，版本变化失效。Core本身不认识geographyCode，不能把新字段直接透传给Core。旧资料侧索引不会再次按不存在的虚拟字段清空结果。

## 合并部署

前序交付V1.10.4（工具，UID1321041310）；产品基线V1.10.2（UID1321041305），并依赖V1.9.3地区目录能力。以backend仓库 `codex/qa-return-20261125` 的26fe79b2为补丁基线。Common为产品修改；QuoteSvr只有新增Java组件测试，生产源未改。NotificationSvr生产源、FiccBaseSvr、Core、前端均无本次修改。

先合并并构建/install Common 0.1.1-SNAPSHOT，再通过既有Jenkins流水线重建并部署QuoteSvr与NotificationSvr，确保两服务实际classpath加载更新后的同一Common。不能只更新其中一个。沿用既有清理旧jar步骤，不能让不同版本Common混入运行目录。无服务配置/数据库迁移变化，不要求手工复制example。

补充交付用户此前要求的 `sales_trading-create.sql`（18表、92列注释）和回滚验证脚本；这是空库初始化工具，**不是本次升级迁移，不在已有QA业务schema执行或切库**。当前未提交的SQL README文字删除不属于本次功能，保留原工作区，不混入交付。

## 增量Python自动化测试

将 `tests/geography_code_regression.py` 放到既有headless-tests目录，复用V1.10.1已发的cgws_ficc_tests/database.py、transport.py、GatewayBridge及Python3.9+/psycopg2环境；依赖文件hash见manifest，未变化不重复发送整套测试库。

使用现有 `config.local.json`：bridge、gateway、accounts.trader、accounts.observer、databases.dm、databases.ficc、allowWrites=true。两个测试账号必须可登录且具有报价/提醒权限；两库连接只读，服务端写操作走真实网关。databases结构沿用V1.10.2说明，不随包提供凭据。

```powershell
python -X utf8 geography_code_regression.py --config config.local.json --report geography-run1.json --state geography-state1.json
```

在隔离测试环境串行执行，不是压测。脚本选择尚无相关有效报价的CRM联系人，创建六条测试报价，核对跨用户对价提醒和混合地区查询，创建一个分组，再清理报价/分组并恢复提醒偏好；业务审计仍保留。运行中不要并发人工修改这两个测试账号的提醒偏好。若cleanupErrors非空，先按state清理残留，不反复重跑。

默认三券2228017.IB、032680496.IB、1724005.IB；可通过geographySampleSecurityIds替换为三只本地真实DM券：第一只省份与后两只不同，后两只需不同区县，均在有效券范围且Base可查。缺少正例会失败，不造数据。

另附更新后的V1.10.4 `tests/test_console_live.py`，放回ficc-api-client/tests；取消固定85字段断言，保留既有字段兼容断言。复用已发ficc_console.py，运行：

```powershell
python -X utf8 tests/test_console_live.py --config ../headless-tests/config.local.json --report console-geography.json
```

Java：Common执行GeographyFiltersTest及既有筛选相关测试；QuoteSvr执行GeographyCoreTest,MunicipalOtherFilterTest。本机Common20项、Quote5项通过。

## 实际验证与未验边界

本机真实网关84项通过：新旧条件、父子重叠、同字段OR、跨字段AND、非法参数、保存分组、Quote/History/View/Price BEST及QUOTE/Notification查询。六条测试报价与分组均清理，cleanupErrors=[]。纯Python控制台另7项真实只读检查通过。第一次运行保存分组断言预期变量复用出错，已修正测试并完整重跑；首次清理同样成功，失败证据保留，不作为产品成功证据。

本地没有河北/小店区活跃券正例，截图组合由组件测试覆盖，真实链路用北京、江苏、四川样本；请QA用130000+140105做现场回归。未改客户端，未进行新地区树页面/缓存验收；未做QA部署、压力测试。此包为后端接口验证通过的候选源码，**不是完整端到端验收版本**。请QA回传合并提交、两服务构建/实际Common版本、Python报告和前端页面结果。
