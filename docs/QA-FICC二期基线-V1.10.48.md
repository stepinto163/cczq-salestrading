# V1.10.48：FICC二期候选基线交付

前序邮件V1.10.47（UID1321041445）；前序产品V1.10.45，一期QA基线V1.10.44。此包为二期候选，产品合并提交d8ea8f97。不是把二期直接替换到一期生产的部署指令。

## 合并内容与顺序

1. 在QA当前维护的sc-app-common上review/apply `iteration1/shared-library-patches/sc-app-common/0001-optional-deferred-tcp-reply.patch`，保留notifyByteFilter等现有扩展及原Git历史。提案b2bf536，基线f36ee23。构建运行兼容库后再构建本包Common、QuoteSvr、NotificationSvr；不能用本机旧共享库整包覆盖QA源码。
2. 本包提供Common、QuoteSvr、NotificationSvr完整组件源码，累计覆盖V44后尚未交付的Quote OMS/PMS/VMS拆分、同券有序/跨券并行、异步算价20ms窗口及8算价线程、缓存、并行准备/有序批量落库、输出队列及日志优化。包含V45恢复能力，并适配重构后的内存目录和提交顺序。
3. GW仅更新仓库`iteration1/GW/config/log4j.ini`两处位置格式：短日志器名代替调用栈类名/行号。没有改前端协议或客户端源码。Notification保留每用户独立流水号、分线程和既有提醒语义。
4. 按仓库Jenkins/Salt生成配置和依赖，不手工复制example。两服务日志改用Log4j2 XML，构建前clean，避免javalib残留旧Common、Log4j1或冲突SLF4J绑定。原DBPoolConfig.ini/ATS_ROOT规则不变。
5. 数据库包含Quote `007-event-retention.sql` 和Notification `006-source-checkpoint.sql`，均作用于各服务配置的FICC业务schema，DM/IBOR只读。Quote水位触发器采用提交阶段延迟约束触发，保留真实PG并行事务测试。已有检查点/水位迁移请按源码启动逻辑核对，不写死schema。
6. Quote与配套共享库按整体升级/回滚；Notification恢复能力随Quote一起回归。客户端、FiccBase、CRM、Cal、Login、BondSearch Core沿用已发送基线，未随本包重发。共享Cal仍需QA核对8并发容量。

## 本机验证与必须保留的限制

- Quote相关77项、恢复/异步41项通过；Notification134项通过、2项负载跳过；恢复工具17项通过。
- 两真实账号的提醒/已读、热恢复、停机两次更新补差、冷恢复5项通过；四笔和1000券联测通过。
- 万券、30在途A/B/B/A四轮逐券核对通过。预热A最终提醒13.898秒，B两轮13.513/13.558秒，约改善2.6%；首轮冷A20.223秒不能用来宣称日志独立提速33%。每轮9978算价成功、22失败，失败状态同样校验，未冒充算价全部成功。
- 这是2个账号、1个提醒接收者、30个在途请求；不是30个独立用户容量验收。前端页大小200。未跑UI、跨主机HA、长期稳定性或生产；完整239场景原有依赖/样本缺口仍需闭环。
- 本机共享库验证使用保留原运行Jar其他内容的最小兼容扩展，QA应在其现用源码完整构建后重新验收。

详细记录及每轮数据：`docs/reviews/FICC-二期基线整合与联测-20261213.md`、`docs/test-results/ficc-phase2-integration-20261213.json`。

## 增量Python脚本

沿用已交付纯Python协议测试基线V1.10.25及后续修订；V45恢复增量、V47重启工具继续有效。本包仅带V44以来变化的测试模块、探针及必要新增脚本，不发送整套用例。没有C#依赖。

```text
python -m pip install -r iteration1/headless-tests/requirements-performance.txt
python tools/verify_quote_notification_integration.py --config config.local.json --securities securities.json --suite-dir iteration1/headless-tests --report joint.json --quote-pid <本轮Quote进程号> --count 4 --concurrency 2 --allow-test-writes
python tools/verify_notification_log4j2.py --console console.log --startup startup.log --logs NotificationSvr.log
```

每个用例代码内标明目的、输入、预期。securities.json是实际Base可查询到的不同信用债代码JSON数组，脚本不会伪造上游属性。先4笔，逐档确认机器响应后才使用1000/10000与30在途。需要另行配置独立进程看门狗，禁止同时跑A/B。

连接/账号沿用现有测试config格式；额外增加：

```json
{"phase2Integration":{"notificationSchema":"ficc_refactor_notification_本轮唯一后缀"}}
```

Quote测试schema须以`ficc_refactor_quote_ab_wide_`开头且quotes表为空；两个服务均需配置到专用schema，网关必须是本机专用测试入口（localhost/127.0.0.1）。两个账号必须不同，避免单点登录互踢；需具备测试券查看、报价、筛选分组与提醒权限。PG启用track_commit_timestamp才可对照真实提交时间。启动真实服务后等待READY及网关可访问，再运行。脚本不启动/部署服务，不自动提升负载；不能在共用QA业务schema或生产运行造数。

脚本恢复临时分组/偏好，但保留专用schema中的报价与历史供复核，不是生产无痕测试。日志核对需同一次启动的完整文件，滚动丢失的文件不能被当作完整证据。各纯Python探针依赖现有`cgws_ficc_tests`包及psycopg2，新增性能进程采样依赖psutil；具体见requirements-performance.txt。

其他新增协议回归运行和覆盖清单见`iteration1/headless-tests/PROTOCOL_BASELINE.md`，继续使用已发送的完整基础测试包，再叠加本包变化文件。请回传：合并提交、实际Jar哈希、部署配置、失败用例原请求/响应及各阶段耗时。未获得回邮前台账仅标已发送，不标合并/部署/验收。
