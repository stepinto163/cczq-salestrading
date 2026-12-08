# V1.10.33：向前端提供Core完整地区目录

前序交付V1.10.32；本次为QuoteSvr增量源码候选。用户最终确认“不支持查询”，覆盖此前中途提出的支持查询范围。本包没有改Core、Common、NotificationSvr或客户端。

## 接口约定

- 目标服务：`QuoteSvr`，沿用现有GW登录会话。
- Topic：`ficc.bondsearch.regionTree`，与Core原主题相同。
- 仅提供完整地区目录，不开放筛选后的树、报价范围、关注列表或分组统计。
- 数据：`BondSearchHost.regionDirectory()` → 当前Core快照 `regionTree(null,null,true)`。DM `area_info`及Core装载的债券地区信息为来源，不增加其他资料来源或数据库查询。

```json
{"requestId":"region-1","includeEmpty":true}
```

成功响应沿用`Code / Msg / requestId / Data`信封，`Data.nodes`是数组。每个节点完整保留Core原字段：`code`、`name`、`level`、`field`、`count`、`children`，不改名、不压平，也不把直辖市城市代码改成其他编码。

| 字段 | 含义 |
|---|---|
| code / name | 行政区划码 / 名称，直接来自Core |
| level / field | PROVINCE→region、CITY→city、DISTRICT→district |
| children | 下级地区，兄弟节点沿用Core按代码排序 |
| count | Core当前债券数据中该地区的券数，含下级；不是报价数，不随前端筛选变化 |

兼容边界必须明确：

- **本FICC目录入口省略includeEmpty时也返回完整树**；显式true同义。显式false或非布尔值返回1001，不默默更改请求。原Core查询协议默认false，本期没有开放该查询模式，客户端固定传true。
- 非空filter/criteria返回1001中文说明；允许省略、null、空对象，以及filter内空conditions/watchlistIds/filterGroupIds。任何有效筛选、未知参数均不被静默忽略。
- 请求体sid不用于鉴权；只认GW传输会话。未登录或过期返回1003；资料未就绪返回1009。
- 原Core宿主目录方法没有暴露对应watermark。本期不伪造水位，Data.watermark为空/省略，客户端不可依赖它。Core/Common原协议和算法保持不变。

## 前端接入（由同事实施，本包不含客户端源码）

登录后首次打开地区选择器时调用上述接口，按children渲染省市区。保留count字段以对齐Core，但不要把它标成报价数量；目录选择器可不显示count。显式刷新/重新打开时可重新获取，接口无订阅推送。

点击一个节点后，按节点field/code向现有报价/行情/历史/提醒筛选接口传条件，例如：

```json
{"field":"city","operator":"EQ","value":"440100"}
```

地区树接口本身不接收此筛选条件。多选同层级使用IN；跨层级任意多选沿用已有geographyCode适配，不能把各层级条件误拼成AND，也不能以代码位数猜层级。旧字典接口及报价筛选协议没有改变。

## 缓存、生命周期与部署

- Core启动成功后首次完整构建目录，首载失败向上传播并阻止服务冒充READY。
- 独立单线程后台周期刷新；完成后替换完整序列化缓存，失败保留最后成功目录并记录错误堆栈和lastSuccessMillis。
- 请求只解析缓存副本，不回源扫描、不等待后台刷新、不占QuoteService共享锁。现有通用请求日志/鉴权机制保持原样，不能据此宣称整个旧系统已经消除同步I/O。
- 新配置：`region.directory.refreshSeconds=60`，仅控制地区目录缓存从Core重新获取的间隔，不控制DM装载周期。盐模板由`regionDirectoryRefreshSeconds`生成，默认60，必须为正数。
- 源码control及Salt control均注册`BondRegionTreeHandler`；配置/源码必须一起合并。关闭和启动失败都会停止目录刷新线程。

## 合并范围与已有QA差异

- 基线：本方最新V32 `b1cf6ed0c1342dd60f3f5ffeeb9dfb113e05d573`；其Quote部分沿用V30。目标提交见manifest，分支`codex/region-tree-api-20261208`。
- 仅合并本包Quote差异：3个生产Java文件（含1处既有Resource修改）、2个测试文件、5个配置/模板文件。原Core/Common的regionTree契约和regionDirectory能力必须存在；V30主线已包含。不要混用12/4旧版Common。
- QA的Quote `078b528` SQL资源打包修复继续保留，本包不覆盖POM，也不包含该QA差异的源码重导入。
- 保留QA现有SalesDBConfig.ini、数据库schema、所有连接信息和新增handler；禁止用本机完整配置文件覆盖QA。本包提供相对QuoteSvr目录的增量patch，先git apply --check。冲突时按差异合并源码，正常Jenkins自动生成部署配置，无需现场手工补example。
- V32 Notification已发未回邮，本包不重复覆盖；此前通知查询3.586秒仅调查，尚无新优化代码，仍是待办。本包不宣称解决该性能问题。

## 实际验证及限制

- 27项组件测试通过，0失败/0跳过：协议10、Core地区树7、Quote侧10。包含8项新增测试（7目录契约+1实际Resource/隔离PG分发），另含Core宿主及原字典锁隔离回归。
- 验证Core树逐字段保留、直辖市、零计数节点、缓存响应副本隔离、请求不回源、拒绝筛选、匿名/伪造sid、后台失败保留旧目录、慢刷新不阻塞读、业务锁占用不阻塞目录、双配置注册。
- 本机临时reactor编译和jar构建成功；正式产品POM未改，QA正式Jenkins仍需运行。隔离PG35434已停止，不是性能测试。
- Python增量检查器6项自测通过。
- **端到端未完成**：原STC数据库启动仍bind Permission denied；真实GW检查TransportError，0次业务接口成功。没有实际客户端缓存/UI证据，不能记作已验收或生产就绪。

## QA增量自动化测试

复用已发送V1.10.25纯Python套件及V1.10.27/V1.10.28工具更新的`cgws_ficc_tests.transport`和现场`config.local.json`；无新增共享依赖，仅Python3标准库。不重新发送整套工具，也不附账号密码。使用未在桌面占用的测试账号（登录可能触发同账号其他会话退出）。

```text
python tests/verify_region_directory.py --self-test
python tests/verify_region_directory.py --suite-dir <既有headless-tests目录> --config <现场config.local.json> --account trader --service QuoteSvr --report region-directory-result.json
```

只读脚本核对真实登录后的完整树、默认模式、三层结构/排序/计数、与现有三份地区字典一致，以及5类禁止参数明确失败；不创建报价、不改偏好/已读/分组。如刚发生Core刷新导致目录与字典短暂不同，等待缓存刷新后重跑并保留首次结果。

请另由同事接入客户端后核对真实目录响应→缓存→省市区显示→选节点发筛选→结果券地区一致，包含直辖市和零命中地区。回传合并提交、Jenkins构建/部署版本、脚本报告及UI结果；本次SMTP发送不等于合并、部署或验收。
