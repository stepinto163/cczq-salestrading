# 纯Python典型功能回归

本次用例基线截至2026-12-07的V1.10.24：后端工作树84b8567e，QtIntake/CRM沿用V1.10.22。只更新测试工具，不改服务、客户端或Core。

## 运行

Python 3.10或以上；数据库核对依赖`psycopg2-binary`。网关登录、请求、心跳、订阅、推送全部使用Python标准库TCP实现，不需要C#、.NET、Visual Studio、STC客户端、DLL或桥接EXE。Windows/Linux均可运行。

```text
python -m pip install -r requirements.txt
python run.py --profile functional --list-cases
python run.py --config config.local.json --profile read-only
python run.py --config config.local.json --profile smoke
python run.py --config config.local.json --profile functional
```

用`config.example.json`配置现有GW、两个测试账户和只读DM/FICC连接。沿用已有私有配置即可，旧`bridge`键不再读取，可以删除。账号需与客户端一样可以登录；observer必须是不同用户且不能有代操作权限。不要使用日常交易账号。

默认`allowWrites=false`。smoke/functional会新建报价、操作Refer/Unrefer、分组和提醒偏好，必须显式设置为true。运行前检查两账户在样本券上有无有效/待确认报价，有则阻塞，避免触发去重影响原业务。禁止在生产运行这两个模式；生产继续用已交付的专用只读冒烟工具。

如需机构搜索的正向样本，配置`testCounterparty`为真实且有关联的`institutionId`和`contactId`。不配置时允许测试无对手报价，但机构正向搜索会BLOCKED，不能当作通过。DM/IBOR始终只读，不补造评级、地区或含权资料。

## 数量与覆盖

默认functional **219例**，smoke **55例**，read-only **36例**。数量包含前置及阻塞用例；不是接口请求次数。`--list-cases`输出全部ID，无需账号或数据库。数据规模、字典枚举数不增加用例；自定义资料检查也会计入，计划达到300例时在登录前拒绝执行，绝不运行到上限后丢弃余下项目。

| 范围 | 典型检查 |
|---|---|
| 基础资料 | DM代码/分类/含权/到期日；可配置估值、规模等独立SQL核对 |
| 报价录入/管理 | 草稿、确认、修改、版本冲突、Refer、Unrefer、请求重放、权限隔离 |
| 去重 | 原报价只还原一次，恢复报价参与六要素去重；未确认删除不进入正式历史 |
| 六个报价/行情页面 | 今日、历史、信用全部/最优、利率全部/最优，分页、集合、排序、撤销恢复推送 |
| 筛选 | 42类典型字段；剩余期限/发行年份/报量/价格的EQ、IN、GT/GTE、LT/LTE、BETWEEN；同字段OR、跨字段AND |
| 最近筛选修复 | NCD、含权、流动性、评级展望、地区编码、城投其他限定、跨层级geographyCode |
| 搜索 | 券码/名称、机构、归属交易员三种独立条件；真实正反例及与券条件AND |
| 行情价格 | 收益率/净价/全价保留原价格和PriceType，同收益率共享MDPriceLevel，不新增comparableYield |
| 提醒及其他 | 共享分组、对价提醒、已读开关、偏好恢复、CRM列表与ID一致、推荐结构、中文错误不含报价ID |

一个业务用例可以有多次请求和正反断言。例如生命周期是完整序列，不能把其中十次请求算作十个独立覆盖点。详细机器清单由`catalog.py`生成。

## 本轮修正的测试预期

- `remainingYears`筛选采用**当前DM remaining_tenor_day/365**，不再按到期日减业务日重算。历史筛选用当前Core口径，历史显示快照仍保留；不要求两者数值相等。
- `embedded_option=0`才含权，1/2不是含权；缺失布尔按Core false，未知条款保持缺失。
- `municipalLevel=Other`必须同时是城投债；省/异省区县混选使用`geographyCode IN`的OR。
- 异步持久化用有界等待核对数据库最终结果，不因成功回复后的短暂落后误报；超时仍FAIL，不掩盖持续不落库。
- 同一requestId重放必须返回原业务结果；网络超时不自动重发写请求，先记录并核对未知结果。
- 订阅回调在发送subscribe之前注册；拒绝订阅、推送格式错误、队列溢出均明确失败。

## 前置及边界

先按现有启动脚本启动GW/Login、FiccBase、Quote、Notification、CRM及真实计算器。解析由当前山西Parser服务处理，本工具不启动旧解析器替代它；`parserCases`最多12个已确认黄金样本，通过真实`ficc.quote.accurate.identify`验证。未配置时用真实样本券分别测试Bid、Ofr、双边价格/报量以及期限/票面干扰四段文本。节假日、明+N等需要独立日历预期，不猜日期，不代表全部解析修复已验。

QA更正回邮#1367已确认V1.10.24部署、Quote与Notification的Common哈希一致，替代#1364旧状态。#1369实连回归219项中189通过、12失败、18阻塞；本更新纠正工具错误，不能将旧结果当作新版本通过。

**本轮没有完成真实服务端到端验收**：本机依赖当前停止，Ubuntu登录配置仍指向55433；不能用本机TCP端点检查代替真实GW。首次收到候选工具应先跑read-only，再在专用QA账户跑smoke，核对清理后才跑functional。

以下不在219例例行范围：生产压测、30用户容量/并发竞争、CRM重载/超时故障注入、跨日重启/主备、外部真实QT FIX和热过滤、暂停设计的QT待确认Refer、全部解析文本、推荐排序反馈、客户端缓存/页面。仓库保留的历史专项脚本供单独授权排查，不由新入口自动执行，也不能累加后仍宣称219例。

## 证据和清理

每次运行输出`reports/<run-id>/report.md/json`、`junit.xml`、`evidence.jsonl`和`cleanup.json`。记录实际请求/响应、推送、只读DM来源；本地原始证据含业务信息，不直接发公共仓库。环境失败后余下计划全部记BLOCKED，缺正反样本也BLOCKED，不用空结果冒充通过。

默认串行、一次只允许一个主套件进程，有独立超时看门狗；这不是性能测试。默认最多32笔测试报价预算，运行结束通过接口恢复偏好、删除自建组和报价。**审计/历史会留痕**，不是生产无痕测试。发生中断或未知写结果时，停止后续写入，用原账户/同一环境恢复：

```text
python run.py --config config.local.json --recover reports/<run-id>/cleanup.json
```

清理失败写入报告，不算通过。退出码0=计划执行通过且无覆盖缺口，1=失败，2=阻塞/未验范围，3=被看门狗中断。本套件保留UI、外部QT等范围缺口，因此即使所执行业务通过也可能退出2；不要只凭无FAIL当全系统验收。

## 工具自身检查

```text
python -X utf8 -m unittest discover -s tests -v
```

离线检查独立于219例业务清单，涵盖TCP分包/压缩/断线/空闲、首推竞态、失败不重试、清单上限、DM期望、报告和清理保护；不是服务E2E通过证据。


## QA回邮修正与逐例说明

每个用例在源码注释、`--list-cases` JSON和执行后的报告中包含四项：`purpose`测试目的、`inputs`测试输入、`expected`预期输出、`preconditions`前提。源码入口为`cgws_ficc_tests/case_notes.py`，业务函数也有中文注释。完整展开的219例见[用例逐项说明](用例逐项说明.md)。动态取样的实际条件和集合记录在`evidence.jsonl`，说明不冒充实测结果。

本次修正：净价/全价不继承默认yieldType；YY的200为SPECULATIVE_GRADE、210/220为HIGH_RISK；企业性质4/5映射Other，未知999不再猜为Other。映射以已核对iteration_0.1.1 Core默认契约为依据，QA若覆盖过映射须回传实际配置后核对，不能为了通过测试而改业务。

`quote.unrefer-once`必须先配置真实CRM的`testCounterparty.institutionId`及`contactId`，联系人须属于机构；未配置则在写报价前BLOCKED。创建后的真实响应也检查六要素一致且非空。不得手工补入响应字段绕过CRM。两个专用账户、样本券无既有有效/待确认报价、maxQuotes=32保护继续保留。

重跑顺序：在原QA环境先执行39项工具自测，再read-only、smoke，核对cleanup后functional。使用原配置并补有效CRM关联，不切换旧Parser。解析/发行人/owner搜索断言继续保留，不将未定位失败改成通过。回传report.json/md、cleanup.json、样本说明和失败用例对应evidence片段；不得发送密码、认证令牌或整份敏感证据。

搜索范围修正：协议同字段条件按OR合并，因此已有`securityId EQ 单券`时不再追加`securityId IN 全样本`。只有未指定券条件时才补全样本范围；显式券条件必须落在本轮样本内。此前交易员搜索“多9条”与该构造错误吻合，原环境重跑后确认。
