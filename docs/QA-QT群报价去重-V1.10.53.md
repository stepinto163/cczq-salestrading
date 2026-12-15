# V1.10.53：QT群报价只转发一次

## 修改目的

同一群报价被多个长城交易员收到时，归属应统一，而且同一业务行只创建一次。原接入路由即使命中同一规范请求，也会每个副本调用一次QuoteSvr；缺发送人字段时又会回退到含接收账号的事件键。

本次仅改QtIntakeSvr，前端、QuoteSvr协议、CRM匹配、Refer处理不变，不包含其他组件源码。前序交付V1.10.52，主目录起点b44f72dd；Qt组件沿用已发V1.10.38及QA回传294f404的集成源码。QA当前分支的POM坐标、配置现场值和其他较新修复必须保留，按文件补丁合并，不覆盖旧工程。

## 最终行为

- 同一业务行首条得到完整成功回执后，其余接收副本直接复用结果，不再调用create。Inbox仍保留各自接收记录，返回原quoteId，并将回执中的requestId/clientQuoteId适配回该接收副本。
- 缺发送人但有有效negotiationId时，按群、机构、协商号、源时间、动作、原文与报价行识别，不再按接收账号拆开。空值、N/A、-10000不是可靠协商号，仍保留原有不猜测合并的处理。
- 同一FIX内部拆Bid/Ofr时，60源时间和18033协商号原样保留。两侧各一笔，不相互合并；多券、不同价量/价格类型以及后续更新继续保留。源字段完整时原有跨接收人不同协商号的群帖匹配仍有效。
- 完整成功指外层及唯一结果项均0000，requestId匹配，quoteId非空，返回clientQuoteId若存在则必须匹配。超时、逐条失败、缺失或不匹配回执不缓存成功；在途重复明确延后，不能等待同一请求的Future或同时再发一遍。
- 成功回执只在当前连接代次内存保存。Quote连接断开/重连、Qt重启或跨日时失效；恢复时用原requestId重新核实，依靠原幂等避免重复建单。不能持久化一份接入侧成功结果后永久跳过Quote恢复。
- 缓存上限为100000项、估算64MiB（两者同时限制），超出淘汰最旧访问项，随后仍用原请求向Quote核实。没有无限缓存，不承诺故障恢复或容量淘汰时也绝不重试。
- 已经存在的重复报价不自动删除。既有已保存群决定继续恢复，新增协商号兼容索引复用原请求身份。未修改数据库表结构。

日志查看 `QT_GROUP_ROUTING state=DUPLICATE_SUPPRESSED quoteCreateCalled=false`；同一行还打印原requestId、canonicalRequestId、messageKey、rowKey及归属。真正调用create仍有 `FORWARD state=SENDING`。

## 配置与合并

源码及Salt的service.properties均包含：

```properties
groupDedup.policy=INTAKE_ROUTING_V1
groupDedup.receiptMaxEntries=100000
groupDedup.receiptMaxBytes=67108864
```

既有FICC路由数据库、STC只读用户目录、共享DBPoolConfig.ini及ATS路径不变。新参数缺省同上，不要求手工补example。按既有Jenkins打包，Qt服务和匹配Common依赖须一起正确装配；本次不修改Common，也不携带本机私有连接配置。

## 实际验证与边界

- 定向35项通过：三接收人、双边、不同券/改价、缺发送人、超时/逐条失败、连接切换、在途重复、升级恢复及缓存上限。
- 真实本机服务6项通过：Python FIX上游→真实QtIntake进程→真实QuoteSvr/CRM/Base→GW查询，使用STC现存三个有效QT映射，未手工补用户映射或债券资料。前三种单边场景各3份接收记录、1次create、1个quoteId；双边6份记录、2次create、2个quoteId；H更新1次create并更新原待确认记录。最终GW查得5笔且改价正确，5笔均删除，隔离schema已移除。
- 全套本轮Maven执行120项，119通过、1项失败，另有测试进程收尾超时。失败 `StcQuoteOwnerResolverTest.repairedMappingDrainsOriginalHeadBeforeNextMessage` 在改前b44f72dd独立重跑同样失败：旧测试预期阻塞抛异常，而现行逻辑隔离失败条目。未夹带修改这一旧测试/行为，不能宣称全套通过；定向35项正常退出。
- 首次真实启动因本机旧javalib缺StcUserDirectory被启动检查拒绝；换为本轮Maven匹配依赖后通过。首次Python等待FIX超时记录保留，无业务写入。未触碰生产。
- 生产原FIX样本、实际桌面缓存/页面、双机切换及长时间运行未验。本包是供QA复核/回归的候选，不宣称已生产验收。不同价格类型的冲突副本仍按不同业务行保留，本轮没有擅自决定哪个价格类型正确。

## 增量Python脚本

脚本：`tools/verify_qt_group_dedup.py`。每个用例代码旁有目的、输入和预期；无C#，依赖Python3标准库及QA已有V1.10.25系列 `headless-tests/cgws_ficc_tests/transport.py`、`gateway_wire.py`，沿用V1.10.52已经跑通的传输目录，无新增第三方库或共享helper。需要可登录的测试客户端账号，且必须是测试群最终归属人；另需STC中已有三个有效且不同的QT账号映射。

只在独立QA QtIntake实例运行。将该测试实例的FIX目标设为 `127.0.0.1:28689`，SenderCompID=`QA_FICC`、TargetCompID=`QA_QT_FEED`，使用独立inbox和FIX存储目录；不得将生产FIX连接切到脚本。先启动脚本，再启动测试QtIntake。Quote及依赖须先按已有启动脚本启动并就绪。测试自动使用新的测试群号，首个接收账号必须对应登录账号。

在已有私有测试配置中增加：

```json
{
  "qtDedup": {"receiverAccounts": ["第一个真实QT号", "第二个真实QT号", "第三个真实QT号"]}
}
```

```bash
python3 tools/verify_qt_group_dedup.py \
  --config /path/to/qa.private.json \
  --suite-dir /path/to/headless-tests \
  --inbox /path/to/isolated-QtIntake/data/inbox \
  --intake-log /path/to/isolated-QtIntake/main.log \
  --account observer --bond 240210.IB \
  --report qt-group-dedup-result.json --allow-qa-writes
```

主日志需覆盖 `FORWARD state=SENDING`。测试生成5笔待确认报价，结束经GW删除，接收记录/日志保留；不是无痕生产测试。选择QA真实存在的银行间测试券及专用账号。请回传脚本报告、对应接入去重日志和Quote结果，核对create调用数及唯一quoteId，不能只看归属人相同就算通过。QA请另核对页面只出现预期条数。
