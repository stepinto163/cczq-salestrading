# V1.10.71 QT用户目录候选交付

> 2026-12-24更正：本版未隔离QA/生产铺底与查询环境，不得按本文原通用初始化步骤在QA部署。已发UID1321041542通知暂停，使用V1.10.72更正说明；原包保留追溯，生产数据只能用于生产。

前序已核实发送V1.10.70（163 UID1321041539），包含本轮所需V69/V70 Qt基线。开发来源main `2fa5a771`，分支 `codex/qt-user-directory`；最终提交见manifest。只变更QtIntake目录旁路，无前端、Quote、Parser、Cal或Common源码改动。

## 本包内容与部署边界

- QtIntake完整组件源码、相对V70的最小补丁、建表SQL（JAR内资源）、增量Python、使用说明与验证摘要。
- 用户授权的初始目录23679人/716机构，作为单独数据工件附包，不入产品Git或远端工作档案。部署种子位于组件 `deployment/data/qt-user-directory-seed.json.gz`；Maven prepare-package自动复制到Salt `files/data`，源码运行副本随包位于组件 `data`。构建环境须提供随包种子工件；后续只从Git检出时，流水线需从受管工件库取得同一文件，不应手写或从example补数据。
- 现有FICC数据库自动建两张表，不写STC、DM、IBOR。首载不阻塞报价；目录未就绪明确暴露，不能将FIX连通当作目录就绪。
- 生产HTTPS AppID/AppKey不附源码或邮件。读取既有受管 `QtIntakeSvrAuth.properties` 的两项新属性；Jenkins凭据项/参数的绑定位置尚待确认，不能宣称自动查询已部署可用。请回传现有下发来源，本方可继续补齐流水线；禁止以PRL旧测试凭据替代。
- `tools/configure_qt_user_directory.py` 可由配置下发步骤调用，从已有生产查询凭据JSON更新现有Auth文件，保留FIX和其他属性，不输出密钥。它不是另一套运行凭据文件。具体Jenkins调用/凭据绑定尚未实测，不能要求运维手工复制example替代自动化。
- 若QA有较新实现，按补丁逐项合并，保留QA更新；不要整目录覆盖。缺凭据时缓存可读、报价继续，状态明确未就绪；不能把这种降级状态当作刷新验收通过。

## 已测范围

本机隔离FIX TCP接收用户完整原报文 → 生产官方U48 → 本机真实PG事务 → 内存命中 → 重启命中已验证；不预填这笔映射，并断言入箱报价/身份/幂等字段与原Mapper结果完全一致。生产FIX未登录，未发业务报价，未启Quote/Parser/桌面全链路。

新增目录功能及真实PG共11项、121项既有定向回归、Python数据库7项、配置辅助3项均通过，实际结果见 `docs/test-results/qt-user-directory-20261224.json`。故障注入覆盖超时/异常、提交失败、空/不完整目录、冷却期漏查、重启、缺凭据和种子缺失。无性能压测，不以此宣称全系统端到端/桌面/QA部署已验收。

构建时 `-DskipTests` 未覆盖父POM固定设置，意外执行全套测试并触发父POM的30秒fork超时；该次不计全套通过。随后用 `-Dmaven.test.skip=true` 完成最终打包，功能证据仍是上述独立定向运行。没有改父POM或共享库来掩盖失败。

初始导入数不是全市场完备性保证：717家中，光大银行济南分行一家的官方响应为null，名称复核也无用户，继续保留未解决状态。

## 增量Python运行

沿用现有Python3、psycopg2、JDK8/Maven及已有STC/Common本地依赖，无C#、无需客户端账号。只读核对用数据库只读账号；schema按实际环境传入，不在脚本硬编码生产连接。

```bash
# 沿用现有PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD或PGPASSFILE配置。
python3 tools/verify_qt_user_directory.py database --schema sales_trading --minimum-active 23679 --report qt-directory-readonly.json
```

已知样本可加 `--institution <18068> --nick-id <18058> --qt-number <官方QNo>`。未提供则该项明确NOT_RUN，不算验过已知身份。

```bash
# 在源码依赖齐全的已有构建环境执行；180秒进程超时，测试使用父POM的128MB fork堆。
python3 tools/verify_qt_user_directory.py components --repo . --maven mvn --report qt-directory-components.json
```

各测试代码已有目的、输入、期望注释。默认组件模式只执行无外部依赖测试；真实PG测试仅接受localhost/127.0.0.1隔离库，使用 `FICC_TEST_PG_URL/USER/PASSWORD`，自动创建及删除 `qt_directory_test_*` schema，不能指向生产。种子测试另设 `FICC_QT_DIRECTORY_SEED/SEED_COUNT`；官方完整链路还需 `FICC_QT_DIRECTORY_PRIVATE_CONFIG`（已有生产配置）、`FICC_QT_DIRECTORY_FIX`（原FIX样本）、`FICC_QT_DIRECTORY_EXPECTED_QNO`。不具备条件时显示skipped，不能当作通过。此轮这些真实条件均已在本机执行，无需QA替代本机测试。

部署后请核对实际配置、种子文件、`ready/databaseReady/queryConfigured`和表数据；仅QA部署回归，不擅自切生产。回传合并提交、部署版本和实际运行状态，以更新交付台账。

## 回退

停用 `qtUserDirectory.enabled` 后重启即可停用目录旁路；新表可保留，不参与报价业务。回退本轮Java不会改变已有报价和inbox。生产消息重复展开/日志优化是用户明确暂停的另一任务，本包不含其未提交实现；旧QA/桌面待验事项继续保留，不能因本次发送而核销。
