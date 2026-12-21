# main 更新交付 V1.10.61（候选）

本包基线为已发 V1.10.60 / main 9754b051，目标为 main a971495e（产品提交 3bbf4c4e）。完整核对两点间产品差异：Common、QtIntakeSvr、QuoteSvr 共38个文件；另附 main 中质量评测工具及独立复核页。未修改客户端。

## 合并与部署依赖

- QA V60回邮确认：Common iteration_1.1.0/8fa0c73、QuoteSvr rel_1.1.0/b48f074、NotificationSvr rel_1.1.0/476a1ad。main是本方集成分支名，不要求改QA仓库分支。
- 在各组件现有较新QA分支审查对应 patches/*.patch；changed-files仅供核对，不整目录覆盖。保留QA的POM、环境配置及山西ParserSvr交互；如冲突请回传，不能强行退回旧源码。
- 构建Common→QuoteSvr→QtIntakeSvr，运行时三者使用配套Common。NotificationSvr本轮无差异，沿用V60，不重新打包无改动源码。
- V59是未部署的旧四模式候选，本包不依赖它；不要先叠加V59。它的逐笔比较/补缺/身份匹配方案由本包两模式替代。已发V59原包保留追溯。
- 配置及Jenkins Salt模板随源码提供，默认 `mode=QT`，首次启动 `parserCompensation.enabled=true`；热加载文件 `config/parser-compensation.properties`，默认10秒。启用 `mode=PARSER` 前完成隔离实连回归。不支持旧OFF/COMPARE/FILL_MISSING/OVERRIDE值。
- 新建FICC库表 qt_parser_decisions、qt_parser_pending_actions、qt_parser_quote_links，DDL在Qt组件src/main/resources/db/qt-parser-compensation.sql，服务初始化按配置schema建表。启动账号需要对应建表权限；不写DM/IBOR。原历史比较表不删除。

## 行为

QT整组原样使用且不调Parser；PARSER整组使用Parser的券、方向、价格/价型、量、交易日和清算，报价方统一来自首条QT。用户确认前提是一段批量文本共用同一报价方，不再逐行匹配。Parser超时、报错、空结果或必要字段不完整，整条回退QT并记原因；无价/空量允许待确认。

热切换仅影响新消息，在途保留已捕获模式，不做跨模式迁移对账。缓存/相同请求合并保留，各FIX身份路由及档案独立。多报价子ID和幂等由Common/Quote配套支持；撤价仅留待确认记录，不自动Refer，前端确认闭环未做。

## 增量测试与数据

运行命令、用例目的/输入/期望、环境依赖见 tools/parser_compensation/README.md；脚本 tools/parser_compensation/replay.py（Python3标准库、无C#），驱动本轮Java测试桥验证真实Mapper/Decorator。Java8、Maven及已用STC依赖沿用；先安装Common并编译Qt test-classes。classpath应包含Qt的test-classes/classes、Common及Maven运行依赖，Linux用冒号、Windows用分号。

历史输入用240条samples-qa.private.jsonl/results-qa.private.jsonl及corpus.private.sqlite，位置见 handoff/tasks/wb-20261220-001/DATA.md；原评测工具邮件UID1321041486、QA数据UID1321041485继续有效。本包提供完整main评测工具以免漏依赖，不含原始日志/数据库/私有配置。约1.6GiB语料和150MiB生产Parser包不经邮件传输，可从上述本机路径单独交接；不能使用QA陈旧Parser jar替代用户提供的生产包。

工具独立复核自检：`python -m unittest discover -s tools/parser_quality/review -p "test_*.py"`；工具HTTP脚本和启动方法见 tools/parser_quality/review/INDEPENDENT_REVIEW.md。该工具是main集成的WorkBuddy 792ff4b3+独立评审版本，WorkBuddy后续b333792f尚不在main，未偷并入本包。原系统11项发现不代表已全部修复。

## 实际验证与QA待验

已做：Qt 193项中167通过、26环境跳过；Quote索引5通过、真实数据库1跳过；main集成定向21通过；240历史样本480模式断言；1656份FIX缓存回放，录制Parser调用282次，身份/档案均1656份。这是离线回放，不是Parser准确率或在线吞吐证明。完整Qt测试两次受父POM128MiB/30秒上限超时，最终独立本机测试POM512MiB/180秒通过，参数没有改生产POM。质量工具此前40项自检和9项真实HTTP通过，浏览器视觉未验。

请QA在隔离环境补做：
1. 默认QT原流程；PARSER真实服务多券/双边/同券多报价、共享报价方、create回执及客户端结果。
2. 10秒热切换、坏配置保留旧模式、超时/异常/空结果整条回退、无价/空量接收。
3. 同文多份FIX缓存合并但每份身份/路由独立，多子报价重放幂等、断线/重启；撤价不自动Refer。
4. 实库三表建表/异步写入/失败告警，PG门控测试（FICC_TEST_PG_URL/USER/PASSWORD），队列和外部依赖故障、主从/性能另行验收。
5. 回传组件分支/提交、构建部署版本、脚本JSON与未通过项；WorkBuddy交叉审查未回传，也需核实。

本包状态PARTIAL：完整FIX→在线Parser→Quote→客户端未验，数据库门控测试未跑，HA/性能未验。原Inbox同步I/O及决策档案恢复边界未宣称解决，不作为已验收版本直接上生产。

前序V60最新QA回邮：已合并部署，核心点差6/6、双行权3/3定向通过；到期收益率缺失前提N/A。包内回归4次被历史通知重投影阻断，页面和完整链路仍未验。本包未改Notification，不冒充修复该问题。此前Qt隔离/页面验收待办继续保留。
