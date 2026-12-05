# V1.10.21：QT接入补齐与超时重试（QA回归候选）

前序统一交付：V1.10.20，163 UID1321041345。QtIntake组件依赖V1.10.15；QuoteSvr依赖V1.10.20及其前序依赖。本包仅两组件增量源码/补丁，不是全组件累计安装包。没有配置、数据库结构、前端、Common或Core改动；配置若有冲突保留QA实际环境配置。

## 本次修改

1. QtIntake收到134/135报量为0时，转为明确的quantity=null，保留原文，记录FIX_MAPPING/NEEDS_CONFIRMATION。双边独立处理，另一边正常报量不受影响；负数仍按原有无效报量处理。QuoteSvr既有规则未修改：空报量可待确认，人工确认本来允许空值；显式填写报量必须大于0。
2. tag100缺失且券码没有市场后缀时，QtIntake保留裸券码发送。QuoteSvr在共享锁外以最多5次本地缓存查询补齐：真实.IB存在优先，否则唯一.SH/.SZ/.BJ/.BC命中才补齐。不扫描全量、不查询数据库、不猜造.IB。不命中或多个非IB市场命中时保留原码，由现有资料校验处理；五只缺资料券的校验不改。
3. NetClientTransport包装出的ApiException 1009（通常NOT_READY）无底层cause，旧转发器因此误入failed。本次识别该异常为可重试，保留原requestId、报文和已固定归属，仍按原有有序队列/1秒间隔重试，不新增并发重发或打乱同券更新顺序。日志明确outcomeUncertain、requestRetained及retryIntervalMillis。其余明确业务失败隔离和既有1009/1099响应处理不变。

## 明确不包含

- 用户明确暂缓Refer：保留REF_PENDING分支，未新增pendingAction、targetQuoteId或撤销接口；此前本地REF草稿已撤回，未交付。
- 跨群173次内容冲突/路由优化继续按用户要求暂缓；账号映射由后台关联；五只缺资料券继续QA核查。
- 不自动搬移旧failed/rejected文件。旧通信失败可能已在Quote成功，不能换requestId盲目补发；跨日QT原消息仍受现有日期校验限制，须单独核查。此次修复防止新1009异常误归档，不等于生产14条旧消息已补发。
- 仍沿用原有有序通信重试，服务持续不可用会等待重试；本包未实现多通道并行恢复。

## 合并

分别在QtIntake和Quote工程根目录执行对应补丁的`git apply --check`，再`git apply`。补丁相对各组件根目录；changed目录供差异复核，不要整份覆盖QA环境配置。manifest列出精确基线/目标提交和文件哈希。不要合入任何旧REF草稿。两服务均需编译部署；建议先QuoteSvr，再QtIntake。

## 增量Python测试

依赖沿用既有版本：Python3.9+标准库、Java8/Maven及项目已配置的依赖仓库；真实接口脚本复用此前交付的ficc_console.py（V1.10.4及后续兼容版本），无需C#桥接或整套headless集。配置沿用gateway、accounts.trader、allowWrites=true；使用隔离测试环境，凭据不随包提供，不修改QA共享连接约定。

```bash
python3 verify_qt_receive_retry.py --project /path/qtintake --maven mvn --java-home /path/jdk8 --report qt-component.json
python3 verify_qt_intake_completion.py --config /path/test.local.json --gateway-script /path/ficc_console.py --intake-auth-file /path/QtIntakeSvrAuth.properties --quote-service QuoteSvr --security 250220.IB --report qt-live.json
```

真实接口脚本先登录、查询实际Base资料，再创建三条标记草稿；检查Bid/Ofr裸码补齐、空报量待确认、同请求重放、显式零报量校验，最终删除测试报价。默认单用户，无压测。父进程90秒看门狗，若超时按报告createdQuoteIds核查清理。Base已存在的真实券通过--security指定，不手工造上游资料。

Quote源码附QtMarketCompletionTest及AsyncQuoteServiceTest新增用例。前者普通Maven执行；后者使用既有FICC_TEST_PG_URL/USER/PASSWORD本机测试变量创建独立临时schema并清理，不能用生产账号运行。未配置PG时会跳过，不能当作验证通过。

## 实际验证与限制

- Qt增量Python：36项通过，含本机真实TCP FIX回环；下游Quote应答为测试替身。
- Quote定向：2项市场边界+1项真实PostgreSQL接收/保存/重启幂等通过。
- 单用户真实GW/Login/FiccBase/CRM/Quote链路：14项检查通过，3条测试报价实际落库且删除，2条空报量核对通过。Ubuntu依赖经原show脚本确认运行；隔离实例最大Quote堆3GB、独立看门狗，已停止。
- 外部QT→真实Quote→同事客户端缓存/页面尚未贯通验收；生产旧失败区未操作；无本轮压测。仅QA回归候选，非全链路已验收版本。
- 首轮PG测试因本机网络权限失败；提权重跑后发现测试对空报量确认的预期不符合既有实现，已纠正测试、未修改业务规则，最终通过。

请QA回邮：合并提交/部署版本、两边零报量待确认页面、缺市场补齐、1009故障后恢复及重放唯一性、原路由/正常报价回归结果。收到结果后再更新验收状态。
