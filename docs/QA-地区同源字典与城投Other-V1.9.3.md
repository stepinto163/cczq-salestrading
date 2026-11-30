# V1.9.3 地区字典同源与城投Other（候选源码）

前序发布V1.9.2（Parser，邮件UID1321041293）；本次后端增量基线为V1.9.1对应5f178bd0。不同组件发布独立累计，V1.9.3不替代V1.9.1的Base票息及V1.9.2的Parser修复。包名：cgws-salestrading-backend-V1.9.3-20261130.zip。

## 最终方案与授权

用户要求我们后端修复城市码、Other限定，随后明确必须和BondSearch Core同源，不能另维护一份；并批准先审查采用新版Core184a10c的地区目录能力。

最初尝试的四直辖市别名转换已撤回，未部署、未交付。最终不把城市改成省份条件、不硬编码另一套编码或名称。

### 地区目录

1. 从QA原版184a10c合入地区目录相关能力：AreaNames、RegionSkeleton、RegionTreeBuilder及其装载/快照/构建器连接，保留原测试；原有构造器保留。增加宿主内部regionDirectory入口供FICC使用。
2. QuoteSvr与NotificationSvr共用Common RegionFilterDirectory，将Core当前地区树平铺为既有filterFields.enumValues及dictionaries。value/code和label/name直接来自Core；不另连一套DM库，不维护城市码表，地区树中的债券count不下发。
3. 原Common硬编码城市列表移除；格式层允许六位城市码，业务层以当前Core城市目录校验。city=110000等不再因以0000结尾被格式拒绝。区县原规则不扩大到省级码。
4. 目录按Core快照身份缓存；刷新后重新生成，返回副本防止污染缓存。此为内存读取，不在每条报价或每次请求上查数据库。

这不是整体覆盖最新版Core：similar/ids新接口、发行人全称装载、其他公共实现差异未合入。原版61文件已在独立本机仓原样提交4ed03aff，原邮件声明提交184a10c和ZIP哈希保留；本次集成差异与原版有意分离。不得把本包称作“完整184a10c升级”。

### 城投Other

```text
municipalLevel EQ Other
    → municipalLevel EQ Other AND isMunicipal EQ true

municipalLevel IN [Other, City]
    → (Other AND isMunicipal=true) OR City

municipalLevel=Other 且 isMunicipal=false
    → 空集
```

只收紧用户确认的Other分支，不改变其他档位或EXISTS既有语义。限制通过Core已有索引匹配取交集；不能直接往原条件追加true，否则同字段OR会把显式false放宽。原请求与保存分组不改写，跨字段仍AND。

## 客户端兼容边界

- 不改客户端源码、不新增前端接口，仍调用ficc.quote.dictionary.query / ficc.price.dictionary.query。
- 城市选项的具体编码随Core数据，旧的Common静态城市表不再是依据。客户端已有全局字典缓存，部署后应重新登录/启动加载字典。
- 如果旧缓存或已保存分组里仍是Core当前目录不存在的110100等旧码，返回“所选城市不在当前债券地区目录中”；不猜测映射或扩大为省份范围。需要按新字典重新保存对应条件。此为明确兼容限制，不声称所有旧分组无感迁移。
- Core数据本身如存在city=区县码，本轮忠实下发并按该码筛选，不在FICC改为另一地理语义；其来源质量仍由DM/Core口径决定。

## 验证

- 城投新组件测试在旧Common上4项全失败，修复后通过。
- Common169项：168通过、1跳过；Core101通过，含同事地区树7项；Quote专项13通过；Notification12项：6通过、6跳过；Python13通过。未重新宣称Quote完整套件通过（前轮既有外部连接fork超时）。
- 最终321项真实网关检查通过：两个字典接口及字段目录一致；31省/450城市/2813区县的编码名称逐项来自真实DM area_info，未下发债券计数。
- 7只真实DM/Base债券，经API创建双方14条报价，覆盖今日查询、历史、报价视图、行情FULL/BEST、提醒查询/视图。城投Other正例012680419.IB；非城投Other如2228017.IB、250220.IB、存单被排除。多选、显式false冲突与四直辖市编码均执行。
- 本机直辖市实际报价样本的city为110101/110102，不是QA报告的110000；本机验证了四整市码不报校验错误、按Core真实行值返回结果，组件验证四整市码匹配正例。QA现有city=110000有效报价仍需现场回归，不以模拟组件代替该现场验收。
- 首轮35检查后被本机22点日终规则阻止确认，清理1条；只为测试临时改00点重启，321项通过后恢复原22点配置文件并重启。15条测试报价独立DB核对均DELETED，视图关闭、提醒偏好恢复。临时运行配置不在源码包内。
- 无UI验收、无QA部署验收、无压力测试；供合并排查回归的候选源码。

## QA合并与回归

1. 先核对本次各组件baseline/target（manifest），保留QA其他改动。Common/Core/Quote/Notification四组件须配套构建部署，不能只替换Common。
2. QA若已完整升级184a10c：Core已有AreaNames/RegionSkeleton/RegionTreeBuilder无需覆盖；保留新版其他API，仅审查FICC宿主regionDirectory增量，Common继续适配。QA若仍3095891：合并本包地区能力及既有V1.8.12集成，不用旧最终文件覆盖新源码。冲突回传具体文件和提交。
3. 重启客户端读取字典，检查北京市选项与Core city实际值一致，再跑原city=110000样本、普通城市/区县及多选组合。Core刷新后再查询字典，检查旧快照选项不残留。
4. 原Other5只非城投应被排除，加入真实udic_status=1且Other的可见报价验证正例；测试Other+其他层级、isMunicipal=false、历史与提醒。
5. 回邮合并提交、运行JAR哈希、原始请求应答及页面结果；不要将本机321项当QA已验收。

本包无配置键、无数据库迁移、无客户端源码。V1.9.1此前已发的Base票息、V1.9.2 Parser不重复包装；后续文本实验仍按用户要求暂停交付。
