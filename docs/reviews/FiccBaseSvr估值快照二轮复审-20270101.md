# FiccBaseSvr估值快照二轮复审

## 结论

收到163回邮1321041605。QA一期rel_1.0.1从cf46ae8修改至e785624，已实现按generation构建、原子发布、恢复60秒资料刷新和同代估值缓存等主要整改；但仍有正确性及验收缺口，**暂不批准合并或生产上线**。本轮未改产品、未连接QA/生产数据库、未运行数据库场景或压测。

附件SHA256：`8004f830d222661add35d4d79e15bd5a45ebbfb43b515702d9f53cadd867c9b9`，与邮件一致。源码位置均相对附件目录。主项目审查起点cdfb3186；候选尚未导入独立Base仓库或主目录产品代码。

QA报告：15/15场景、18/18自检；134794券/224398行数值比对hard=0、soft=0；估值加载5.5秒、整轮资料READY约21秒，全量生成214秒。上述来自回传证据，不是本机复测。21秒是资料刷新/就绪口径，不等同整个进程冷启动或客户端可用时间。

## 仍需整改的重点

### 1. 小样本能够替换正式完整快照（阻塞）

`03_同步与调度脚本/02_sync_generation.py:401`的build_once对`--limit`及`--codes-file`同样执行validate和atomic_switch。validate只检查属于所给样本集合、行数非零，Java snapshotState虽然读取source_scope/source_codes，却不据此拒绝样本代。运行建议的`--limit 2000`会把active切到2000券的子集，其他券估值可能整体消失。

场景测试也明确修改共享QA active，最后再以`--restore-full`全量重建，不是隔离测试；异常退出或恢复失败会留下样本代。建议小样本默认只构建不发布，或使用隔离schema；正式发布必须验证完整范围，测试不能以事后恢复作为隔离保障。

### 2. 清理条件可能删除正在读取的上一完整代（阻塞）

`02_sync_generation.py:312`按`generation <= active-keep`及finished_at早于宽限清理。版本号包含失败代；finished_at是生成完成时间，不是退出active时间。

反例：20代已作为active运行12小时，读者刚选中20；21、22构建失败，23成功切换。keep=3使20满足`20 <= 23-3`，且生成时间早于7200秒，因此立刻可删，尽管它刚退出active且仍可能被读取。此反例不需要读者运行两小时。当前Java两表分别开启事务，元数据检查也与实际加载分离，不能据此证明读者安全。

应按完整版本保留、从退役时刻计算宽限，并提供读者保护或在代消失时明确放弃本轮、重读有效完整代；禁止将读取到的空结果作为完整结果发布。QA所称“数学上不会删到读者”的论证不成立。

### 3. 真实SQL失败后的状态恢复没有覆盖（阻塞）

`02_sync_generation.py:445`异常后直接复用dst调用mark_failed，没有rollback。目标SQL错误/超时后，事务可能已中止，FAILED更新会再次失败，留下BUILDING；cleanup只清COMPLETE/FAILED，会遗留这类数据。数据库事务报错后需显式rollback才能继续发送命令，见[Psycopg官方说明](https://www.psycopg.org/docs/faq.html#problems-with-transactions-handling)。断线时还需重建连接并处理状态恢复，进程被杀的BUILDING也应可回收。

所谓half_way_failure用例以`--total-timeout 0`触发，在第一批写入前抛Python异常，未覆盖已提交部分批次后SQL错误/断线/提交回执不确定的情况。总deadline也仅在批次入口检查，未包住源范围查询、末批写入、校验及发布，不是严格总任务上限。

### 4. 生产数据源兼容仍不完整

`resolve_source:147`只解析单host:port JDBC URL；本机纯函数探测确认双主机URL被拒绝。connect仅设置statement_timeout，不提供DM源schema配置，也不保留URL的schema参数，而SQL使用裸表名。既有Java通过dmSchema/SET search_path绕过基础包URL改写，Python路径没有对齐。`--schema`只用于目标快照，不能修正DM源表定位。需要支持实际生产连接形态，并显式配置/校验源、目标schema；不能因QA public成功就认定生产可用。

### 5. 缓存与校验仍有边界缺口

- FiccReferenceService:205仅按generation复用，但首次loadBoc/loadCsi只加载当时bonds.keySet。相同代下资料券范围扩大时，缓存可能缺少快照表已存在的新增券；须覆盖范围版本或加载完整代。
- activeGenerationFast与snapshotState是两次读取；指针在两者之间切换可能使新代跳过实际行数校验，应使用同一次选代结果决定是否校验。
- finished_at为空时ageSeconds为-1，却可能判ACTIVE；应检查必要元数据完整性。
- Python align_mapping改为全局最新，已诚实说明不同于旧Java的顺序依赖，但Java还在选映射前过滤中债最新日缺推荐行。仍需对照Java最终结果确认整个顺序，而非只比较SQL/归一化后的脚本；既有缺陷修正的业务差异应单独确认。

## 验证实情

- 本机只运行不连库的原包逻辑测试：6项中5通过、1失败（缺上一版SQL比对依赖）。依赖说明已提旧脚本，但单独新包不能直接完成该项，需明确基线包/哈希和文件放置名。
- 从已保存、已核验的上一版邮件包单独读取常量，本机核对BOC/CSI SQL文本相同；未修改原包凑成“全部通过”。
- 本机纯函数确认双主机URL不支持，并检查上述清理反例条件成立；这不是数据库故障或并发端到端实测。
- QA“源行删除”用例通过删掉codes-file中的一只券模拟范围退出，未真实验证源表删除/最新日无推荐；“回滚”是静态配置核查；“重叠”是进程数检查，不能等同对应故障验收。QA正文已承认部分边界，但15/15不能解释为15种真实链路全部通过。
- 下游Base→Quote/Notification→GW→客户端缓存/页面、Java内存逐字段、回滚dm和读期间切代仍未完成。每日自检gate_ready=False；即使以后变true也不替代这些验证。

## 下一步

保留一期候选分支，先修发布范围隔离、读者安全和真实SQL失败恢复，再补生产连接/schema与缓存边界，回传增量代码及针对性测试。不要继续扩大架构范围。本轮仅复审记录，尚未发送第二轮回信或合并候选，QA状态为“回传已收到，复审未通过”。
