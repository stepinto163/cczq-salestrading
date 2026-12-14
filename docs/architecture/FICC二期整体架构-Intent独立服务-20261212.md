# FICC二期整体架构：IntentSvr独立服务修订图

日期：2026-12-12。用途：架构评审；不是已部署架构。

**最新总图**　[二期整体架构](FICC二期整体架构-20261214.md)汇总接入、业务服务、数据来源与归属。以下为历史方案。

**2026-12-14 架构变更**　下图保留 12 月 12 日设计。最新[服务协作图](FICC二期-IntentSvr服务协作架构-20261214.md)中，QuoteSvr、NotificationSvr、RecommendSvr 和 IntentSvr 均调用独立的 BondSearchSvr。交易后管理见[独立 PTSvr](FICC二期-PTSvr交易后架构-20261214.md)。

[查看修订图](FICC二期整体架构-Intent独立服务-20261212.png)。使用内置imagegen，生成与修正提示保存于同名prompt.txt。

用户指出前图仍把模糊报价留在QuoteSvr内。本次把模糊报价、客户意向、条件识别及券范围管理移至独立IntentSvr，客户端经GW直接访问；Core复用对象加入IntentSvr，意向/范围变更独立发给NotificationSvr，持久化单列数据归属。没有QuoteSvr代理IntentSvr的调用箭头；推荐接收客户意向，报价/成交证据来源仍为QuoteSvr。

QuoteSvr保留OMS/PMS/VMS与规划中的EMS；图中蓝色现有复用、橙色二期新增/扩展、紫色内部重构规划。服务边界和逻辑存储不代表必须新增数据库实例。图示替代前稿的模糊报价归属；旧图、旧提示及20261211邮件原件保留，不静默覆盖。

检查：修订首次仍误生成QuoteSvr→IntentSvr箭头，并把IntentSvr向推荐输出标成报价/成交；定向编辑删除误连、标明GW访问、修正证据来源后再核对。最终图片只做文件复制，未手工改像素。尚无二期服务代码、构建或端到端验证；事务/最终一致性等详细实现继续以评审定稿为准，图片不是实施授权。
