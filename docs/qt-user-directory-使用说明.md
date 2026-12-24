# QT用户映射目录

**V1.10.73沿用环境隔离：表结构通用，数据严格分环境。现有23679条铺底仅用于生产，QA不得导入，也不得配置生产查询凭据。**

用途：用报价中的机构信用代码（FIX `18068`）和对手标识（`18058`）找到官方明文QT号。接收人 `18004` 不参与对手映射，不按姓名猜测，不改变报价、路由或去重。

## 查询表

表在QtIntake现有 `db.schema` 中；以下示例以生产 `sales_trading` 为例。

```sql
SELECT qt_number, user_name, institution_name, last_seen_at
FROM sales_trading.qt_user_directory
WHERE institution_credit_code = '<FIX 18068>'
  AND nick_id = '<FIX 18058>'
  AND active;
```

| 字段 | 含义 |
| --- | --- |
| institution_credit_code | 官方OrgID，机构统一社会信用代码 |
| nick_id | 官方NickID，对应FIX 18058；与机构代码组成主键 |
| qt_number | 官方QNo，明文QT号，文本类型 |
| institution_name / user_name | 官方机构全称、姓名或昵称，仅展示用 |
| department_id / department_name | 官方部门编号、名称 |
| user_type | 官方用户类型原值 |
| active | 最近一次完整非空目录仍有此人；成功刷新时不存在的旧用户标为false |
| first_seen_at / last_seen_at | 首次取得映射 / 最近成功目录确认时间；不是报价时间 |

`qt_institution_refresh_state` 每家机构一条：`last_success_at` 为成功时间，`next_attempt_at` 为冷却截止，`failure_count/last_error` 为连续失败次数/受控错误原因，`user_count` 为最近成功人数。目录和成功水位同事务更新。

## 更新规则

- 启动在后台建表、初始化并加载内存。FIX线程只查内存及登记刷新需求，不等HTTP、数据库或文件。
- 未命中按机构合并；同机构正在查询时不重复发起。冷却期内的未命中会记住，冷却结束后台补查。
- 默认每天复查当前环境已知机构，单机构重试冷却5分钟，官方请求间隔至少650毫秒。
- 请求失败、超时、空目录、人数不符、重复NickID、跨机构结果或数据库提交失败，保留旧映射，不清空、不发布未提交的新目录。
- 有界内存：默认最多10,000家机构、500,000个有效用户、1,024个待查/在途机构任务。容量满计数并告警，报价继续；已登记机构后台补扫，机构总容量用尽后新机构须扩容或后续重新触发。
- 生产初始数据23679条、716家；失败的第717家未伪造用户。种子只填从未建立刷新水位的机构，不覆盖较新正式目录。
- 原表中失效行保留，内存只载active。这里维护目录，不表示已经实现发送报价或自动回价接口。

## 配置与状态

源码和Salt的 `config/service.properties` 已显式包含：

| 配置 | 默认值 | 说明 |
| --- | --- | --- |
| qtUserDirectory.enabled | true | 是否启用目录旁路 |
| qtUserDirectory.environment | 本机/QA为prl；PRD为production | 决定API地址、凭据前缀、数据库来源及seed环境校验 |
| qtUserDirectory.seedFile | 本机/QA为空；PRD为./data/qt-user-directory-seed.json.gz | 生产工件仅由生产流水线提供；QA无铺底时正常空表启动 |
| qtUserDirectory.refreshSeconds | 86400 | 已知机构周期刷新间隔 |
| qtUserDirectory.cooldownSeconds | 300 | 单机构成功/失败后的未命中冷却 |
| qtUserDirectory.requestIntervalMillis | 650 | 官方请求最小间隔，不能低于550 |
| qtUserDirectory.timeoutMillis | 5000 | HTTP连接/读超时，各自计时；不是报价处理超时 |
| qtUserDirectory.queueCapacity | 1024 | 待查加在途机构上限 |
| qtUserDirectory.maxInstitutions | 10000 | 内存机构状态上限 |
| qtUserDirectory.maxUsers | 500000 | 内存有效目录人数上限 |

凭据从既有 `$ATS_ROOT/control/QtIntakeSvrAuth.properties` 按环境读取：
- PRL：`qtUserDirectory.prl.appId` / `qtUserDirectory.prl.appKey`，地址 `https://prl.qtrade.com.cn`。
- 生产：`qtUserDirectory.production.appId` / `qtUserDirectory.production.appKey`，地址 `https://www.qtrade.com.cn`。仅生产兼容V71无前缀的旧键；PRL不会读取这些旧生产凭据。

配置需要重启生效。通用源码/QA部署包不再自动携带生产seed。生产工件单独管理，Jenkins凭据与生产工件绑定仍需核实。`configure_qt_user_directory.py` 必须显式传 `--environment prl|production`，并校验来源凭据环境匹配。

刷新状态表新增 `directory_environment`。V71只能查询生产，故旧状态记录迁移标记为production；运行环境不符或存在无来源水位的活跃用户时，目录拒绝加载并告警，报价继续。不自动删除或伪改数据来源；如果QA已误导生产数据，应先核对再单独处置新目录表。


现有状态响应新增 `qtUserDirectory`，分别看 `ready`（可读内存）、`databaseReady`、`queryConfigured`，以及人数、排队、失败/拒绝计数、最后成功时间。`queryConfigured=true`仅表示配置格式正确，实际远端成功以 `REFRESHED` 或数据库成功水位为准。

日志搜索 `QT_USER_DIRECTORY`：`READY`、`REFRESHED`、`REFRESH_FAILED`、`CAPACITY_LIMIT`；凭据缺失是 `QT_DIRECTORY_HTTPS state=NOT_READY`，已加载缓存仍可读且FIX继续。尚无映射时返回空，不猜QT号；回价方应明确等待目录补齐。

## V1.10.73配置入口整理

AppID现已随源码/Salt显式生成，QA为107090227、生产为107100239。配置生成、环境核对和增量用例统一放在Qt组件deployment/qt-directory，打包后为qt-directory；原tools/configure_qt_user_directory.py仅兼容入口。详情见[本次交付说明](QA-QT分环境配置整理-V1.10.73.md)。PRL对手机构目录已有实查，但QNo仍空，不能声称明文映射或发送通过，不可用生产目录补缺。
