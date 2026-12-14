# V1.10.51：补发 main 已合入的冷启动修复

日期：2026-12-14。前序交付 V1.10.50（163 UID1321041454）；本包适用二期 V1.10.48，不是一期分支整体升级包。

## 本次只合什么

用户明确要求：补发 `codex/notification-startup-time-column` 最后一次源码更新合入 main 的增量，不重发整个二期重构。

- 原一期源码：`7c6e86e33b30acc5572a5298c8e09d39c940d11f`，V1.10.49 已发。
- 本地主目录 main 对应提交：`dd12cfe862bcc73ea0a77d4855ddf4d501e1cd95`，此前未单独作为二期增量发送。
- 二期交付基线：V1.10.48 / `d8ea8f97`。本包对该基线提供 Common、NotificationSvr 两份组件补丁，共 8 个源码/配置/Java测试文件，以及既有增量 Python。**没有 QuoteSvr、GW、客户端、共享库或完整二期源码覆盖。**
- 本机 main 后续已合入 V1.10.50（`4852bd07`）。QA 最新 UID1321041456 报告 Notification `rel_1.0.0` 已合入 `b57e8b68508508454b7972d46e606972ed6a39a4`，Jenkins #26 已部署 QA；必须保留这项有界线程及断库恢复修复。

## 修改内容

1. Common 将普通 SQL 与启动恢复 SQL 的超时分开配置；普通默认 8 秒，Notification 恢复默认 30 秒、socket 45 秒。恢复事务结束后还原普通预算，不设无限等待。
2. Notification 启动自动建立可空 `create_time timestamptz` 和旧写入兼容触发器；独立后台分批回填、并发建索引。保留原 JSON、历史记录、已读信息和客户端协议。
3. 工作集保持“全部有效提醒 + 当日创建记录”；按正式时间列分页，迁移未结束仍有旧数据兼容分支。
4. 源码配置及 Salt 模板同步；Jenkins 沿既有流程生成，不要求手工复制配置。

## QA 合并方式

目标是你们维护的二期 main。先在其当前提交建立合并工作分支，保留一期已修复的较新内容：

```bash
# 分别在对应组件仓库根目录执行
git apply --check /path/patches/Common.patch
git apply /path/patches/Common.patch

git apply --check /path/patches/NotificationSvr.patch
git apply /path/patches/NotificationSvr.patch
```

若目标已通过其他路径包含 V1.10.49，不能重复套补丁；核对等价代码后登记“已包含”。若目标包含 V1.10.50，保留固定线程池、连接恢复及配置，不用 `changed-files` 中的历史文件覆盖整个当前文件。`changed-files` 仅供补丁审阅、定位冲突，不是复制部署指令。若检查失败，回传冲突及目标提交后再处理。

本包不包括 V1.10.50：该增量已独立发送且 QA 确认合并；二期 main 若尚未包含它，请沿 V1.10.50 原包增量合入。也须保留 QA QuoteSvr 的 TBase 修复 `8456d70/e5c95f8`，本包不碰 Quote 文件。V1.10.48 已列出的共享库异步应答扩展等依赖仍然有效。

先顺序构建 Common，再构建 NotificationSvr；使用实际 QA 依赖和数据库回归。不直接切生产。请回传各组件 main 的目标提交、Jenkins 构建、Jar 哈希、合并冲突与未通过用例，确认后再安排生产切换。

## 随包 Python 与运行方法

`tools/verify_notification_time_column.py` 与 V1.10.49 已发脚本字节一致；每例都有目的、输入、预期注释。Python 3.10+、既有 `psycopg2-binary`；真实网关部分复用 V1.10.25 起已交付并持续更新的纯 Python `cgws_ficc_tests` 传输基线，不使用 C#。无需新凭据文件格式。

```bash
python3 tools/verify_notification_time_column.py --config /path/qa.private.json --schema YOUR_FICC_SCHEMA --account test2 --suite-dir /path/headless-tests --wait-seconds 300 --report time-column-result.json
```

配置沿用 `databases.ficc.dsn`、`gateway`、`accounts`；`--account` 是配置内的账号别名。6 项数据库只读检查，加 1 项真实网关登录/设置/提醒视图检查。省略 `--account` 只检查数据库。服务升级由 QA 部署流程执行，脚本不替代启动迁移、不造业务数据、不预填字段、不改变已读状态。7 项全绿不代表非空提醒/页面验收；须使用已有非空提醒用户另行核对。

请在隔离 QA 环境分别验证旧表首次升级、回填完成后重启、检查点恢复、无检查点恢复、已读保持；完整加载计时看 `NOTIFICATION_WORKING_SET ... elapsedMillis`，不要把末个空分页的 `pageMillis` 当成全量时间。

## 已验证与未验证

- 本次是已验证代码的定向补发，没有新增产品实现；重新核对组件补丁、精确文件哈希、V1.10.48 可应用性以及 V1.10.50 后续增量保留，不启动新服务或压测。
- 历史本机证据：一期真实接口 6 项、Python 7 项；main 当时相关真实 PG 组件回归 23 项。万券、30 在途属于 V1.10.48 测量，不冒充此次 main 最新组合重新跑过。
- QA V1.10.49 的约 16 万条回填和合并部署已确认；完整工作集由 4639ms 到 431ms，10ms 是末个空分页。QA 后续 UID1452 已报告普通 VACUUM 无改善，legacy 空分支热点尚未解决，本包不宣称彻底消除冷库性能风险。
- QA UID1456 的 V1.10.50 回邮：真实 PG 140 项通过，线程结构已实证；专用实例断连注入、双账号 Python 功能因依赖未具备未跑，不能升级为生产验收。本次二期合并后的现场端到端、非空/UI、主备、长稳和规模验收仍待 QA。

源码包、邮件与 manifest 统一使用 V1.10.51，V1.10.49/50 原包与证据保持不变。
