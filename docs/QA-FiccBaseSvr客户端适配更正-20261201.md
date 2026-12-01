# V1.10.0客户端适配要求更正

依据唯一有效同事基线colleague_20261029/stc-client源码核对，本次不修改客户端。此前说明“设置Ficc.BaseService即可切换”不充分，应按以下实际调用点修改。

## 必须修改

1. `STC.SalesTrading.Plugin/Gateway/GatewayTopics.cs:112`，`ficc.reference.*`当前硬编码返回`BaseSvr`。客户端配置client/STC.exe.config虽然已有Ficc.BaseService=FiccBaseSvr，但全源码检索未发现该key的读取，不能把配置存在当作路由生效。请同事将FICC资料同步路由改到FiccBaseSvr，或真正读取此配置；保留宿主STC其他BaseSvr路由。
2. `Gateway/Contracts/Base/BaseRecord.cs`目前没有showTenor/dataVendor；`Shared/Reference/ReferenceMapper.cs`也未映射它们。需要接入服务端字段、经过本地缓存/持久化保留；remainingYears保持DM数值年限，showTenor专门用于期限文本展示。
3. `Shared/Reference/ReferenceCache.cs:115,140`当前调用BondTerm.Calculate并把结果写回RemainingYears；`Shared/Reference/BondTerm.cs`用STCHelper.SetShowTenor从当天/到期日/行权日重算，行情及报价回填多处调用。DM来源应使用后端showTenor，不再覆盖remainingYears；DM权威缺失保持缺失，不偷偷回退STC。旧非DM路径可保留原行为。

## 已支持及验收

- optionDate模型和ReferenceMapper已经接收，不需重新发明字段；maturityDate最终到期日、optionDate下一原始行权日含义保持。请求主题ficc.reference.sync和分页/增量消息结构不变。
- 本基线MainViewModel启动ReferenceSyncService，源码未找到Ficc.ReferenceSyncEnabled的读取；此前说明中的该开关不适用于当前基线，不能用加这个配置替代代码检查。
- 同事修改后进行一次FICC资料全量同步，确保旧缓存中缺少的新字段被更新。新服务命名空间变化会使服务端返回全量；若之前已接过新服务而缓存缺字段，则需主动重建FICC缓存/检查点，不删除宿主STC缓存。
- 核对网关请求实际目标FiccBaseSvr、原始响应→BaseRecord→持久缓存→页面：2228017.IB等含权券、250220.IB等不含权券、DM缺失值；确认remainingYears数值未被显示字符串覆盖。历史报价已有冻结展示资料仍应保留，不替换为今天的资料。
- 本次仅源码核查，没有编译或UI验收，没有更改前端源码/部署配置。此前475Python检查只覆盖服务接口，不覆盖这段客户端路由和期限转换，不能据此认为客户端已兼容完成。
