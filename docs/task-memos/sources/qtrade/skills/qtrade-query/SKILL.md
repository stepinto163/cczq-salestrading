---
name: qtrade-query
description: 查询腾讯企点QTrade机构用户和用户所在QT群，复核QT号与NickID及消息加密ID映射，生成用户或群维度报告。用于QTrade只读HTTPS查询及结果整理，不用于Qt桌面框架、FIX登录、发消息或交易写入。
---

# QTrade只读查询

使用随附Python标准库脚本完成真实查询和报告。沿用当前任务已确认的环境、机构和授权范围；本技能本身不授权生产调用、扩大机构范围或建立FIX会话。已有明确授权不重复确认。仅整理已下载结果时不重新请求接口。

## 入口与凭据

- Python 3.10+，无需第三方依赖；下列脚本路径相对本技能目录。
- 生产`www.qtrade.com.cn`，测试`prl.qtrade.com.cn`。脚本要求显式`--environment production|prl`。不要把FIX的域名/IP/端口用作HTTPS地址。
- 优先读取对应环境的进程变量：`QTRADE_PRODUCTION_APP_ID`/`QTRADE_PRODUCTION_APP_KEY`，或`QTRADE_PRL_APP_ID`/`QTRADE_PRL_APP_KEY`。也支持`--app-id`和通用`QTRADE_APP_KEY`。用户明确指定的本机配置来源可在本地读取到运行内存。
- 不把密钥放入命令行、技能文件、报告、日志或Git；不把历史聊天日志路径作为可复用凭据配置。缺少凭据时只问缺失信息，不跨环境试用其他密钥。交互终端可不回显输入KEY；无终端且没有环境变量时脚本退出。

## 用户查询

```powershell
python scripts/qtrade_query.py users --environment production --app-id <appid> --org-id <统一社会信用代码> --output-dir <本次输出目录>
```

`--org-name`与`--org-id`二选一，对应`InquireType=1`；两者均不传则为`InquireType=5`本机构查询。`OwnQtNO`只在类型5提供，不要为取得它继续重复类型1。类型1的`QNo`可能需供应商权限，以真实响应为准。比较两种查询时按NickID核对用户集合和QT号，保留历史失败/空值结果。

## 用户所在QT群

```powershell
python scripts/qtrade_query.py all --environment production --app-id <appid> --org-id <机构信用代码> --output-dir <输出目录>
```

脚本先查询用户，用真实返回的`NickID`作为群接口`userId`，每批最多20人串行查询。只查已有名单的群可用`groups --users-json <qtrade_results.json>`，或重复`--user-id <NickID>`。参数和状态字段区别见[协议说明](references/protocol.md)。

区分明确空群列表、用户漏返、重复响应、业务失败。核对请求/返回用户ID集合、每批状态、关系总数、按groupId去重群数。不能按姓名/群名去重，也不能把本机构在群用户称为全群成员。

## 文件报告和映射

查询脚本输出完整JSON与基础HTML。按群列成员或需要双向ID映射时用离线报告脚本，不重复查询生产：

```powershell
python scripts/qtrade_report.py --input <qtrade_results.json> --view groups --output-dir <报告目录>
python scripts/qtrade_report.py --input <qtrade_results.json> --view mapping --output-dir <报告目录>
```

映射优先使用当前用户非空QNo，否则OwnQtNO。需要补足空字段可加`--own-users <同环境同appid的补充目录>`（类型5或已包含QNo的更新目录），只按NickID补足并保留来源时间；不同环境/appid、姓名冲突或QT号冲突不可静默合并。

`mapping`导出users/by_nick_id/by_qt_no及HTML；`groups`导出每群成员姓名/部门/QT号、人数及群ID，并提供可搜索HTML。群快照无QT号时可用`--own-users`补充已验证目录，注明两个快照时间不同。缺失QT号保持缺失，不拿NickID代替。

## 与消息加密ID核对

用户问NickID是不是消息加密ID时，读取[身份字段与验证边界](references/identity.md)。使用同环境真实历史报文逐值核对，不建立新FIX连接或发消息。18058与18004可能是不同的人，不能直接配对。PRL实证仅报告样本范围，不推断生产全量或QQ用户均通过。

## 验证与交付

- 汇报HTTP、业务码、数量、字段非空/唯一性、未完成项；HTTP200不代表业务成功。认证/权限失败不靠更换姓名或盲试参数解决；用户确认配置变更后可定向重查。
- 明细只保存本地输出目录。项目工作备忘/Git只收聚合证据和无凭据脚本，不存完整用户/群明细或聊天正文。遵守当前项目的记录入口，不将一个项目入口用于所有任务。
- 以当前结果为准，不把历史56人/560群作为固定预期，也不把旧QNo空值当永久限制。
- 每次用新输出目录，不覆盖旧快照。浏览器若禁止本地文件预览，保留限制并做源文件/数据检查，不绕过策略。

续接同一本机工作区时可读取[本机上下文](references/local-context.md)。
