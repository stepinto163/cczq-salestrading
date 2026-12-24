# V1.10.73：QT配置和数据按环境整理

前序V1.10.72，163 UID1321041543已核实附件；本包在最新main整理配置及交付结构，保留V72目录环境校验，不修改报价、群路由、Parser及发送协议。

## 合并范围

QtIntake完整组件源码及相对V72补丁；`tools/configure_qt_user_directory.py`保留旧入口，转到组件内部同一实现。未随包更新Common、Quote、Parser、Cal、客户端；沿用既有兼容依赖。暂停中的Parser重复展开/日志改造未包含。

| 配置 | 本机 / QA.APP | PRD.APP |
| --- | --- | --- |
| qtUserDirectory.environment | prl | production |
| AppID | 107090227 | 107100239 |
| Auth中的密钥键 | qtUserDirectory.prl.appKey | qtUserDirectory.production.appKey |
| HTTPS | prl.qtrade.com.cn | www.qtrade.com.cn |
| FIX服务 | GREATWALL_SECURITIES_PRL，prl-ws.qtrade.com.cn:8106 | CGW_SECURITES，211.159.251.149:8106 |
| 铺底 | 默认空，不导生产目录 | 生产工件23679人/716机构 |

环境参数统一在组件 `salt-formula/cgws-ficc-saletrading-qtintakesvr/config.yaml`。新增显式AppID随环境渲染，密钥仍从既有 `$ATS_ROOT/control/QtIntakeSvrAuth.properties` 读取；本机源码默认PRL。工具在源码的 `deployment/qt-directory/`，Maven/Salt生成到部署包的 `qt-directory/`，无需另外取主仓库tools目录。

配置生成时使用 `configure.py --environment ... --credentials-json <同环境受管配置源> --auth-file <既有Auth> --service-file config/service.properties`。会检查来源环境及AppID与渲染值一致，拒绝时不写Auth；保留原有FIX账号、intake.token和其他参数。`verify.py`只读核对FIX地址、应用前缀和seed来源。具体命令见组件的 `deployment/qt-directory/README.md`。旧说明的手工复制example步骤已替换。

本机资料入口：`D:/workspace/greatewall/qtrade/ENVIRONMENTS.md`。PRL与生产分别位于prl-query、production-query，配置、结果、数据不混放。PRL私有配置来源为用户本轮提供的信息；密钥和用户明细不进Git或源码邮件。现有Jenkins受管配置绑定需按此入口核对，不能声称邮件发送即远端已配置；不擅自改共享Jenkins库。

## 本轮实际验证

- 12项增量Python：实际Salt模板生成两环境、错误环境/AppID拒绝且Auth不变、保留FIX和token、幂等、部署核对、错误FIX/seed拒绝、当前环境缺密钥时不回退生产、工具打包入口。
- 兼容V72的6项Python配置检查；最终ZIP检查打包后追加。
- 11项Java目录/源码与模板配置回归，无失败或跳过；Maven构建成功，工具实际进入Salt staging并与源文件一致。
- 用刚提供的PRL凭据在隔离配置副本上运行随包工具，成功生成并核对配置；原FIX和intake字段保留，活动服务配置未修改。
- 官方PRL HTTPS实际查询：本机构4人均有OwnQtNO；实际PRL报文机构兴银理财（91350100MA33FNRJ78）返回3人，一个NickID精确匹配FIX18058，但QNo/OwnQtNO全部空。

因此**PRL机构查询可用，但当前对手机构明文QT号仍未取得**。请QT确认测试AppID对 `InquireType=1` 的 `QNo` 字段权限；不要导入生产同名机构用户来规避。发送不能使用空地址或错误环境的地址，本次不是发送功能验收。

完整QtIntake服务重启、FIX发送、数据库映射恢复、客户端及远端Jenkins流水线未在本轮重测；V72两项PRL完整链路仍待验。本包是配置整理候选，不能标为整体验收通过。

## QA需要回传

1. 按QA较新源码逐项合并，回传提交和渲染配置核对结果；不要覆盖QA已合的其他修复。
2. 确认没有导入V71生产seed。若曾导入，先回传两张目录表的来源和数量；不清空报价表、不直接把production改成prl。
3. 绑定PRL的AppID/Key到现有Auth；生产目录工件只允许生产流水线取用。无需回传密钥。
4. 反馈PRL对手QNo字段权限及实际发送验收结果；配置通过与业务发送通过分别记录。

## 增量Python运行

```bash
# 组件源码根目录；Python3标准库，无客户端账号，无网络或业务数据库操作。
python3 deployment/qt-directory/test_environment.py --component . --report qt-env-tests.json

# 主仓库或本交付包根目录，沿用V72检查并校验最终源码包不含seed。
python3 tools/verify_qt_directory_environment.py --repo . \
  --package cgws-salestrading-backend-V1.10.73-20261224.zip --report qt-env-package.json
```

既有数据库只读检查 `tools/verify_qt_user_directory.py` 同包保留，用QA连接和 `--environment prl --minimum-active 0`，依赖既有psycopg2；不得用生产23679作为QA预期。每个新增用例代码有目的、输入、期望注释。不重发全量测试集、不要求QA代替本机已完成的配置检查。
