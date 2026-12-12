# V1.10.46：一期真实服务重启规模测试脚本

状态：**仅完成脚本准备及离线自检，真实服务测试未执行。** 用户要求“先准备脚本，稍后再实测”；本次没有启动/停止服务、登录网关、操作数据库或生成报价。V1.10.46是测试工具增量，不是新的服务部署版本，服务仍依赖V1.10.45一期候选。

## 测试目标与计时

目标为10万只券，每券1笔有效报价。数据通过真实GW创建到真实QuoteSvr；Quote保持运行，只重启NotificationSvr，由后者从Quote同步。不是在独立探针中复制30万条JSON，也不是仅测检查点读写。

1. 从真实BaseSvr分页读取有到期日且尚未到期的唯一券，固定资料版本。数量不足立即失败，不生成模拟券补齐。
2. 通过真实Quote创建接口确认录入，等待有效报价、唯一券、计算完成数均达到目标。造数及真实CalSvr计算属于准备时间，不计入恢复时间。
3. 在专用测试schema清除Notification的两张来源检查点表，执行已有停止/启动命令，验证`PAGED_COLD`全量分页恢复。
4. 经真实GW查询全部Quote和Notification分页，核对完整券集合、报价集合、版本、价格、数量、归属人、交易日及计算结果；不是只核对首屏或READY日志。
5. 等待完整检查点提交，再重启Notification，验证`CHECKPOINT`恢复、同样的完整内容及提醒ID集合。
6. 通过业务接口撤销本次报价，恢复测试账号原偏好；历史记录保留，不直接更新报价表。

单边报价用“我的最优报价”产生一券一条提醒，测试不要求存在双边对价。停机期间增量修改、跨日、跨机器、外部QT、已读状态和GUI不包含在本脚本本轮断言中；此前少量报价补差/已读验证不能替代本次规模验证。

结果区分：

| 指标 | 含义 |
| --- | --- |
| `sourceReadyMillis` | 服务日志记录的来源恢复及派生结果追平耗时 |
| `restartCommandToReadyMillis` | 发起启动命令至本次READY，包含进程/依赖启动 |
| `verificationMillis` | READY之后全分页内容核对耗时 |
| `status` | 业务正确性及清理状态；PASS不自动表示满足5秒性能目标 |

两个恢复耗时都要与5秒目标比较并分别报告，不用局部来源耗时代替完整启动时间。

## 源码与依赖

- 独立分支：`codex/phase1-notification-fast-resume`。
- 本机工具位置：`C:/Users/loong/.codex/worktrees/phase1-notification-fast-resume/ficc/tools/verify_notification_restart_scale.py`，同目录`test_verify_notification_restart_scale.py`。
- 本包只新增这两份Python及说明/自检证据；不改Quote、Notification、Common、Core、前端、Salt或生产配置，不包含其他聊天的Quote重构/二期。
- Python 3.10或以上；运行时需要既有`psutil`和`psycopg2`。离线自检及`plan`仅用标准库。
- 复用V1.10.25已发送的纯Python`cgws_ficc_tests/transport.py`、`gateway_wire.py`及`__init__.py`，来源提交`779401ca875e263bb3ab4bd6e929ff8a95dd7cf7`；V27/V28后续测试修正不改变这两个传输文件。本包manifest列出依赖文件SHA256，不重发整套测试库，不需要客户端DLL。
- 使用现有headless私有配置的`gateway`、`accounts`和`databases`，账号密码、连接串不得放入交付包或工作档案。

## 运行前环境约定

稍后获得实测窗口后，通过已有启动脚本启动共享依赖和**专用**一期Quote/Notification，确认没有其他任务占用/替换同名服务。脚本不代替Jenkins部署、不自行创建注册机制。两服务必须使用全新、不同的`ficc_scale_`前缀测试schema，由服务原有DDL初始化；现有业务库禁止使用。

脚本应运行在能直接检查服务PID的同一操作系统内：Ubuntu服务就从Ubuntu运行Python，不能将WSL PID当Windows PID。启动/停止数组须调用该环境已有脚本，且只控制这两个专用实例；保留共享GW、Login、CRM、Base、Cal。

在现有私有JSON配置中增加`restartScale`。以下只是测试参数格式示例，路径必须对应稍后专用实例的真实路径；**不是要求修改生产部署配置**。

```json
{
  "allowWrites": true,
  "restartScale": {
    "isolatedTestEnvironment": true,
    "approvedSymbols": 100000,
    "quoteSchema": "ficc_scale_quote_restart_01",
    "notificationSchema": "ficc_scale_notification_restart_01",
    "database": "ficc",
    "account": "trader",
    "minAvailableGiB": 4,
    "batchSize": 20,
    "batchDelayMillis": 100,
    "price": "2.5000",
    "recoveryTimeoutSeconds": 120,
    "totalTimeoutSeconds": 1800,
    "allowCheckpointReset": true,
    "notificationLog": "/test-run/log/NotificationSvr.log",
    "services": {
      "quote": {
        "pidFile": "/test-run/QuoteSvr.pid",
        "workingDirectory": "/test-run/QuoteSvr",
        "propertiesFile": "/test-run/QuoteSvr/config/service.properties",
        "commandToken": "QuoteSvr"
      },
      "notification": {
        "pidFile": "/test-run/NotificationSvr.pid",
        "workingDirectory": "/test-run/NotificationSvr",
        "propertiesFile": "/test-run/NotificationSvr/config/service.properties",
        "commandToken": "NotificationSvr",
        "start": ["/absolute/existing-scripts/start", "NotificationSvr"],
        "stop": ["/absolute/existing-scripts/stop", "NotificationSvr"]
      }
    }
  }
}
```

PID文件支持单个数字，或`{"pid": 123, "started": 1797000000.0}`，`started`是进程创建的Unix秒数。路径、进程工作目录、命令参数和实际`db.schema`必须匹配。启动命令继承现有ATS_ROOT等环境，并应及时返回、写出最新PID；不能指向另一任务实例。JVM堆/CPU限制沿用受限测试启动参数，运行前人工核实，不自动放大堆。

独立Python看门狗监测两服务RSS、系统可用内存、总时间及阶段时间。可用内存低于4GiB、时间超限或Quote来源进程发生替换时终止本轮；不会杀替换后的Quote。启动前要求至少保护线再加2GiB可用内存。默认只运行明确指定的一档，不自动升级规模/重试。

## 命令

不连接任何服务的计划与自检（本次仅执行这些）：

```bash
python3 tools/verify_notification_restart_scale.py plan --symbols 100000
python3 -m unittest discover -s tools -p test_verify_notification_restart_scale.py -v
```

以下真实运行命令**待用户安排测试窗口后执行**，会创建/撤销测试报价、修改偏好、重启Notification、清除专用来源检查点：

```bash
python3 tools/verify_notification_restart_scale.py run --config /absolute/private-config.json --suite-dir iteration1/headless-tests --output test-results/notification-restart-100000-run1 --symbols 100000 --allow-test-writes
```

可先单独运行1000只券作接口预检，但必须同步设置`approvedSymbols=1000`；不同规模分别授权、分别创建全新专用环境和结果目录。脚本不会自己升到下一档。原先的1万/10万合成检查点预检不能算本工具的真实服务预检。

失败清理：看门狗中止时不自动重新启动服务或增加负载。确认资源恢复和环境仍专用、通过既有脚本恢复Quote后，再执行：

```bash
python3 tools/verify_notification_restart_scale.py cleanup --config /absolute/private-config.json --suite-dir iteration1/headless-tests --output test-results/notification-restart-100000-run1 --symbols 100000 --allow-test-writes
```

`cleanup`按持久保存的唯一`clientQuoteId`前缀查回本轮报价并调用Refer。创建请求超时时保留原请求；只有显式cleanup可重放原幂等请求以确认结果，不把超时当作未写入。清理未完成会返回失败，原测试失败报告不覆盖。清理会保留测试历史及schema；本工具不执行DROP SCHEMA。

结果目录`result.json`、`resources.jsonl`可用于汇总；`cleanup.private.json`、`created.private.jsonl`和启动输出可能含业务信息，只留本机，提交/邮件前检查。不能将仅READY、仅计数或仅离线自检通过写成完整规模验收通过。

## 本次验证与待办

- 15项纯离线自检通过，覆盖无副作用默认入口、写入门禁、schema/负载限制、Quote替换中止、看门狗中止、真实资料筛选、分页重复/缺失、关键字段及日志轮转/半行。
- 初测发现Windows CRLF尾字符差异，已修复并重跑；新增自检时一次测试代码位置错误已修正。保留失败事实，不影响任何业务服务。
- 默认10万券计划输出成功；Python语法/交付文件检查见随包证据。
- **尚未运行真实服务；10万有效券是否足够、每券Cal资料是否齐全、冷/热恢复耗时、完整业务结果、内存峰值和失败清理均需实测。**若真实资料不足，先报告实际数量/阻塞，不擅自复制模拟资料或放宽断言。
- QA先review脚本及专用环境参数，收到测试窗口安排后再执行；当前不建议据此升级生产或关闭V45规模待办。
