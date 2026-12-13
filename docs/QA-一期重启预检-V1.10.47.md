# V1.10.47 一期真实重启预检和脚本修订

前序工具 V1.10.46，服务沿用 V1.10.45 的 c4936c1f。仅替换两份 tools Python 文件。独立一期分支，不引入重构、二期或前端改动。请停止使用 V46 的单笔最优断言。

## 本机实际结果

- 通过真实 GW 及 BaseSvr 取到 132931 条资料，按券码去重并过滤过期或缺日期后剩 118722 只。只用本机既有算价成功记录选券码，计算结果仍由本轮真实服务生成。保持同一个 QuoteSvr，停止 Notification，真实新建并确认 1000 只券各一笔，1000 笔全部有效且算价成功，真实报价视图完整分页已核对。
- 冷启动从 Quote 读取 1000 个价格快照，加载阶段 265 ms，来源 READY 391 ms（已包含加载），启动命令至 READY 14104 ms。启动总时长超过 5 秒。报价序号 2000、价格序号 3000、拒绝 0。版本采用本地 Windows 独立 JVM 和 Ubuntu Cal 依赖，2 个逻辑处理器限制，Quote 2 GiB、Notification 1 GiB、FiccBase 768 MiB 堆。
- 首先发现 V46 漏开报价流和订阅，空视图返回 1009。补齐 stream.open、订阅 pushTopic、view.open 后实测 0000。冷启动后的提醒校验仍失败。NotificationService.bestIds 要求同券、同方向、同计价、同收益率类型和同清算速度下至少两笔才能比较，单笔不会生成 MY_BEST。首轮误用该断言，未证明同步丢失。
- 首轮脚本报告清理不完整，具体抛错原因未保留。独立查库确认 1000 笔全为 REFERRED、有效报价 0、偏好已恢复。留下测试历史。保存的检查点已是撤销后状态，不能用于证明撤销前 1000 笔内容完整。结束后可用内存跌到 4154396672 字节，外部保护程序关闭本轮三个实例，公共网关等保留。没有证据表明 JVM OOM 或内存泄漏。
- 真实检查点重启、修订后完整性复验、10万券、GUI、跨机和生产均未验收。未批准重新加压。QA 先审查，待专用测试窗口及资源确认再执行。

## 本次工具修正和运行

沿用 V46 的私有配置与命令，复用 V25 原生 Python 传输，Python 3.10+、psutil、psycopg2。V46 的配置文档仅沿用环境和命令部分。新增可选 restartScale.sampleSecurityIds 券码数组用于限制真实取样范围。脚本只选真实 Base 返回且未到期的券，仍要求所有报价算价 READY。指定名单不足会失败。

脚本通过 Quote 创建临时关注分组，开启关注提醒。前 1000 只券通过 GW 分页校验提醒及报价字段，全部券通过 Quote 分页及冷、热恢复后新提交的来源检查点逐笔核对报价关键字段、价格簿对应的报价 ID、序号和完整集合。更大规模的提醒验证仅覆盖前 1000 只。计时不包括准备报价、等待检查点落盘或结果核验。清理时删除本次关注分组、撤销本次报价、恢复原偏好并有界等待异步落库。17 项离线检查通过，更正后真机复测待办。

默认计划和自检不启动业务服务。真实命令会写入数据、重启 Notification 并清空专用来源检查点，必须使用独占测试实例及两个新的 ficc_scale_ 前缀 schema。沿用原启动脚本和不低于 4 GiB 的内存保护线。单档测试不自动升级。以下 run 和 cleanup 在获准窗口使用，cleanup 只用于失败后人工确认的恢复操作。

~~~bash
python3 tools/verify_notification_restart_scale.py plan --symbols 1000
python3 -m unittest discover -s tools -p test_verify_notification_restart_scale.py -v
python3 tools/verify_notification_restart_scale.py run --config /absolute/private-config.json --suite-dir iteration1/headless-tests --output test-results/restart-1000-new --symbols 1000 --allow-test-writes
python3 tools/verify_notification_restart_scale.py cleanup --config /absolute/private-config.json --suite-dir iteration1/headless-tests --output test-results/restart-1000-new --symbols 1000 --allow-test-writes
~~~
