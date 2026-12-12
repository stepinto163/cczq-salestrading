# 重构前协议黑盒基线（P0工具候选）

本工具复用纯Python `run.py`、真实GW登录、DM取样及隔离数据清理，不改变服务或客户端。当前新增19个可执行场景，带原有219例共238例；设计中的其余41个RF场景尚未实现，不能把规划279例写成已覆盖。RF004覆盖跨券并发client身份冲突及重发；RF019覆盖撤销最优报价后的补位及原价格字段。RF014/016/021覆盖价格并列、按档深度及独立View；RF025同时校验同操作多View聚帧；RF026验证固定快照与后续更新连续衔接。RF015/027/029补充过滤后重编号、更新后分页及View容量/关闭边界。

## 运行

依赖和连接沿用 `TESTING.md`、`requirements.txt`。测试工具基线为V1.10.25及其后QA测试前提修正；新增文件不能单独替代既有transport/database等模块。两个不同测试账号、可读DM/FICC连接、真实CRM对手方和业务隔离schema均须先准备。只在专用测试环境设 `allowWrites=true`，不能对生产运行functional。

```bash
python run.py --config config.local.json --profile functional --refactor-baseline --list-cases
python run.py --config config.local.json --profile functional --refactor-baseline --run-id before-001
python protocol_baseline.py pin-config --report reports/before-001 --config config.local.json --output config.fixed.local.json
python run.py --config config.fixed.local.json --profile functional --refactor-baseline --run-id before-fixed
python protocol_baseline.py collect --report reports/before-fixed --runtime-manifest runtime-before.json --output artifacts/before-001.json
```

`run.py`保留独立子进程、超时看门狗及清理清单。新增场景最多同时发两个请求，用于验证竞争语义，不是吞吐压测。不自动启动/停止服务或提升负载。

只运行本次增量：`python run.py --config config.local.json --profile functional --refactor-only`，共20项（环境准备＋19项），不代替完整238项回归。正式before/after分别使用新的隔离业务schema，固定同一批真实券码；API删除仍保留历史，不能复用历史累积的schema冒充相同起点。配置maxQuotes=50仍保留硬限制；不在失败时自动扩大预算。此前完整235项已运行，存在真实依赖失败及样本阻塞；扩展后238项全套尚未运行，新增三项复用已有报价、不扩大造数预算。不能把20项增量通过写成全量通过。

第一次用于发现真实样本；正式before/after均使用生成的`config.fixed.local.json`，通过`baselineSampleSecurityIds`固定2至10只券及顺序。每次仍真实读取DM/Base，缺失或不唯一就BLOCKED，不能自动换另一只券。固定代码不等于冻结数据，字段/业务日变化仍须在证据差分中审查。生成配置包含原账号/连接信息，只能本机保存，不能提交Git或随包发送。

运行清单由运行者根据**实际进程加载的Jar/classpath及配置**取证，不得只填源码HEAD。`components`每项需要`name`、64位`sha256`和取证来源`evidence`；源码启动可对有序的classpath文件路径/哈希清单整体取SHA256，保留清单。顶层还需`environment`、`businessDate`、`configurationFingerprint`。QA应同时记录Login/GW/Base/CRM/Cal等实际依赖、数据快照与两个账号权限。配置只共享哈希，不共享密码。缺失依赖须明确记为缺口，不能宣称基线完整。

## 新增场景

每个用例的目的、输入、预期和前提直接写在 `cgws_ficc_tests/refactor_cases.py` 对应方法的中文注释里。

| 编号 | 验证内容 |
|---|---|
| RF001 | 同六字段两条草稿并发确认，最终一笔ACTIVE、一笔REFERRED |
| RF002 | 同报价同版本两个更新竞争，只有一个成功，失败者不能覆盖胜出者 |
| RF009 | 同一原报价并发Unrefer，仅一笔新报价生效，原报价不变 |
| RF010 | 改券后去重命中目标券，旧券索引不残留 |
| RF044 | 成功应答后get为新值，已打开View追平且不倒退 |
| RF005 | 同requestId并发重发，返回相同结果，版本只增加一次 |
| RF006 | 同requestId不同内容返回冲突，原请求仍可重放 |
| RF007 | 同/跨券混合成功失败批次按输入位置返回，重放不再次生效 |
| RF011 | 机构与联系人均空时，沿用原版不做六字段去重的行为 |
| RF025 | 两个待确认报价View共用Stream，真实推送连续编号、两View均收到变更 |

RF025显式设置`status=["PENDING_CONFIRM"]`，先验证草稿在两个View内，再更新数量。原版默认只查ACTIVE；不能把错误的测试条件造成的无推送认定为产品缺陷。

## 重构后比较

用同一数据、权限与业务日运行candidate，再采集为另一个文件：

```bash
python protocol_baseline.py compare --baseline artifacts/before-001.json --candidate artifacts/after-001.json --output artifacts/diff-001.json
python -X utf8 -m unittest discover -s tests -v
```

默认严格比较JSON类型、值、字段缺失/null、数组顺序及推送内容。耗时只留在原始证据中，不参与协议比较。允许用`--rules identity-rules.json`显式配置生成ID别名路径，例如：

```json
[
  {"path":"/observations/*/request/requestId","group":"request"},
  {"path":"/observations/*/reply/requestId","group":"request"}
]
```

这只处理上述两条路径，不会自动处理其他层级的ID。别名保留重复引用关系、类型、前缀及长度；价格、版本、流水号和业务时间禁止按这种规则忽略。时间变化、异步事件交错等仍会报告差异，需按已批准业务契约评审；当前工具没有自动判定所有最终一致性场景等价的能力。

`collect`拒绝覆盖已有产物。存在失败、阻塞、覆盖缺口、用例证据缺失或清理未完成时输出`INCOMPLETE`。比较不完整产物，即使完全相同也返回`BLOCKED`，不会把已知故障固化成黄金结果。`MATCH`只表示采集协议相同，始终`accepted=false`，不等于业务验收、UI通过或允许开始所有重构阶段。

原始报告及证据仅本机保存；采集工具保护明确的认证字段，但这不是全量业务脱敏器，不要直接把证据上传Git/邮件。对外仅交付汇总、缺口和脚本。本次没有改变产品DPS/FIX日志策略。

## 本轮实测边界

2026-12-12本机只读预检36项通过。早期结果见 `docs/test-results/quotesvr-refactor-p0-20261212.json`；空schema回归及OMS首步抽取见 `docs/test-results/quotesvr-refactor-p1-20261212.json`。山西Parser不可达，部分筛选缺正反样本，客户端UI、外部QT、故障恢复/HA及压测未验。首步机械抽取尚未拆锁，不能作为整轮重构验收。
