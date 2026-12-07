# V1.10.25 纯Python测试工具候选

这是测试工具更新，不含服务、客户端、Core或生产配置修改。前序V1.10.24服务源码仍需先部署，Quote/Notification必须使用相同Common。

将headless-tests合入原iteration1/headless-tests，删除旧bridge/GatewayBridge.cs与build-bridge.ps1；旧artifacts/bridge不再需要，不要再运行旧构建入口。保留你们私有config.local.json，去掉bridge键即可。包内无任何C#源码、DLL、EXE、密码或原始业务日志。

新主入口run.py：functional219例、smoke55例、read-only36例，少于300的限制在运行前检查。历史专项脚本仅为兼容旧排查同步改为Python，不由新入口自动执行，不属于219例主清单。全部依赖已附，只有Python3.10+及requirements.txt中的psycopg2-binary，不需要原ficc_console.py路径或STC客户端。

详见headless-tests/TESTING.md。先用专用测试账号及私有配置跑read-only，再跑smoke，清理核对后运行functional。测试写入留审计，不在生产跑功能写入；不要自动加压或启动外部FIX。

本机30项工具自测通过；真实GW因本机服务停止连接拒绝，没有完成219例业务验收。QA回邮1364确认V24仅本地合并、未部署，且运行中的Common不一致。请回传部署版本、主套件JSON/JUnit结果和清理情况；不能以本邮件或离线PASS作为服务验收。

此前V22/V23/V24已发送项目不重复混包；未部署/未验事项仍保留。暂停的QT待确认Refer协议未实施。无新增服务配置/数据库迁移。
