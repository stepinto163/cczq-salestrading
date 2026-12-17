# V1.10.58 【对价】筛选候选

前序交付V1.10.57，UID1321041479，产品提交7087f449；开发起点最新main/a31d8047。基于此前列排序及点差改造增量，涉及Common、QuoteSvr、NotificationSvr，不整包覆盖一期旧分支；保留QA现场较新改动，冲突回传。

## 修改

新增可选顶层 `twoSidedOnly`，用于信用/利率BEST View、提醒View及普通提醒查询。缺省/false保持原结果；true按现有summary双边券口径筛选。无新表、部署配置、外部调用或前端源码。Common先构建，再构建/部署两服务并核对Common版本。

最优复用已捕获的bid/ofr资格；提醒在每个View内维护候选方向计数和券成员索引。普通改价仅处理变更行，只有单双边资格改变才更新同券其他行；增量推送包含那些自身内容未变但资格变了的提醒。旧请求不增加全量候选集合扫描，不新加锁或I/O。

详见 `docs/protocols/对价筛选接入-20261217.md`，前端同事增加顶部开关并沿用View重开、查询、推送机制。价格交叉/点差正负均不参与本筛选。

## 验证

- Common17、Quote43、Notification33项通过，合计93；1项可选9800条性能样本跳过。本机真实PG隔离组件回归。
- 15项真实GW通过：两市场、单边排除、负/零点差双边保留、summary一致、跨页、false兼容、两服务撤销/重入推送、已读范围、普通提醒query与View一致、非法参数。真实数据示例及推送计数在证据JSON。
- 同券分成两条单边提醒、跨用户不配对、读状态切断另一侧、未变兄弟行的推送移除/恢复、普通改价不重算同券所有行，另有组件及真实PG服务测试。
- 第一次新增组件测试漏传既有必填pageSize，纠正测试后通过。一次在服务注册前发请求1003，无写入；首轮尝试单笔触发“我的最优”前提错误，查源码确认同方向至少两笔，改用真实关注分组产生单边提醒。未手工补写通知，未改既有触发逻辑。
- 共17笔含复测报价均REFERRED，真实关注分组已删除、设置恢复，隔离服务及两个schema清理，原PG保留。
- 客户端按钮/缓存/页面未改未验，**候选仍需QA/前端端到端验收**。未做新压测或HA，不能据93组件用例宣称性能达标。本机Cal离线，使用原始收益率验证双边，无新增Cal依赖；V57真实换算两项、Qt历史隔离验收仍各自待办。

## 增量Python

`tools/verify_two_sided_filter.py`，各用例注释测试目的/输入/期望。Python3.9+标准库，无C#、无需数据库驱动或直连权限。依赖沿用V50/V52的 `tools/verify_notification_bounded.py` 与V25及后续headless传输 `transport.py/gateway_wire.py`；均未改，不重复覆盖，哈希见manifest/证据。

```bash
python3 tools/verify_two_sided_filter.py --suite-dir iteration1/headless-tests --config local.private.json --accounts trader,observer --bonds 240210.IB,2228017.IB,260210.IB --allow-qa-writes --report two-sided-result.json
```

使用既有gateway/accounts配置且allowWrites=true；两个专用账号、三券真实有效，前两券分别为RATE/CREDIT以覆盖市场入口，两账号在三券上不得有有效报价。需Quote/Base/Notification/登录/GW注册及SOURCE_SYNC READY，不以TCP端口开放当初始化完成。脚本创建最多7笔报价及两个唯一命名关注分组，最终Refer/删除分组/恢复设置，**仍留历史，不用于生产无痕测试**；不修改DM/IBOR。

异常看同名.cleanup.json核对不确定创建/分组，不能直接反复跑。用现有独立超时及内存看门狗，脚本不含并发压测。请回传合并号、部署号、15项JSON、三页按钮/翻页/推送验证和未验范围；本包不授权生产部署。
