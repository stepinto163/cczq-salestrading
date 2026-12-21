# QtIntake Parser空值重放修复 V1.10.62（候选）

前序V1.10.61/main a971495e；QA已合Common11e49ab、Quote05111a3、Qt dd3dcb5＋构建参数990fdec（回邮UID1321041504）。本包只更新QtIntake的ParserDecisionJournal及回归测试/增量Python；保留QA的990fdec POM覆盖、现网配置和ParserSvr交互，不更换Common、Quote或Parser二进制。没有前端协议、数据库结构或业务匹配规则变化。

## 修改目的

同一原文的第二份FIX复用决策档案。旧档案用默认JSON序列化，省略price:null、quantity:null；Inbox保存空值，因此把重放误判成EVENT_CONTENT_CONFLICT。用户17:31日志的3次冲突均符合此路径，首次6笔报价仍成功待确认。

1. 新决策档案使用与Inbox相同的JsonUtils.toJson（WriteNulls），完整保留空值。
2. 旧档案读取时，仅对reason=PARSER_WHOLE_MESSAGE的finalQuotes恢复适配器必有但旧文件省略的price/quantity空键；不重写旧文件、不重新生成子ID、不清空Inbox。
3. Inbox完整内容比较不改。真实价格/数量/方向改变仍是冲突。QT回退记录形状不改变，合法无价/空量报价保留。

本次不处理Parser把标题解析为无价Ofr的问题；不能以删除所有无价报价代替标题识别。仍需单独优化Parser。

## 增量Python（标准库，无C#）

源码包含两项Java回归文件；Python统一组织执行并检查本轮XML，不把旧报告或跳过当作通过。依赖Java8、Maven及V61配套Common/STC依赖，均沿用QA现有构建。Maven使用离线模式，先按QA正常构建准备依赖。

```bash
python3 tools/parser_compensation/verify_null_replay.py --project /path/to/qtintakesvr --maven /path/to/mvn --java-home /path/to/jdk8 --output /tmp/parser-null-components.json
```

Windows可传mvn.cmd。输出文件须为新路径。5个专项目的/输入/预期均写在对应Java测试方法及Python函数注释中：新文件空值/零值、旧档案pending及sent重启重放、真实变化仍冲突、QT回退不改、双边原文Stage重放只解析一次且保留三笔原输出。脚本总进程180秒超时，不是压测。QA保留990fdec模块测试堆512m/180秒配置。

## QA真实场景验收

在隔离QA环境沿用PARSER模式和现有生产Parser包；重新发送此次标题＋Bid/Ofr原文，保证包含同文多FIX及两个群接收人。不要先删空价行、手工补字段或清空Inbox来绕过问题。另核对已存在旧决策档案的重放。截取本场景从FIX接收到最终队列清空的完整日志，启用现有DPS正文级别；只包含本轮场景，避免其他业务干扰计数。该新场景应有一次Parser调用，三笔输出中含无价行。

```bash
python3 tools/parser_compensation/verify_null_replay.py --log /path/to/qa-scenario.log --output /tmp/parser-null-qa-log.json
```

日志模式预期：1次Parser、空值报价到达、重复事件及群抑制有证据、零EVENT_CONTENT_CONFLICT、所有create逐项0000/PENDING_CONFIRM、无同requestId多次create、最终pending=0。输出仅统计，不复制凭据和正文。此命令用于新场景；单独重启重放可能不再调用Parser，需独立核对不能套用一次调用断言。

页面需人工核对合法无价报价与双边价量仍正确；脚本的日志通过不替代页面和数据库验收。旧17:31日志应判FAIL（3次冲突），已作为负向样本核验，不能把旧日志当升级后结果。

## 合并与验证边界

在QA现有Qt分支应用patch，不覆盖整个工程。若出现冲突保留现网较新实现并回传。更新后请回传组件提交、构建部署版本、上述JSON及对应日志时间段。

本机仅完成组件实际落盘/重放和录制日志检查，未连接QA FIX，不启动第二个争抢账号的FIX会话。真实服务→QuoteSvr→客户端修复后端到端待QA重跑，版本仍为PARTIAL候选，不授权部署生产。此前V61其他未验事项不因本修复关闭。
