# V1.10.72：纠正QT目录QA/生产隔离

前序V1.10.71（UID1321041540）误把生产铺底放进通用部署路径，且查询地址固定生产。本版修正；紧急更正通知UID1321041542已发。V71原包不覆盖、不复用；请先暂停其目录部署，不能把生产23679条数据导入QA。

## 最终配置

| 项目 | 本机/QA.APP | PRD.APP |
| --- | --- | --- |
| qtUserDirectory.environment | prl | production |
| qtUserDirectory.seedFile | 空，不铺生产数据 | ./data/qt-user-directory-seed.json.gz |
| HTTPS地址 | prl.qtrade.com.cn | www.qtrade.com.cn |
| Auth中的账号键 | qtUserDirectory.prl.appId/appKey | qtUserDirectory.production.appId/appKey |

旧无前缀appId/appKey仅在生产兼容，QA不回退使用。配置助手增加必填 `--environment`，目标与凭据文件环境不符则拒绝且不改变原Auth。生产、QA的Jenkins凭据分别绑定，未取得QA自身查询权限前，QA `queryConfigured=false`，不能宣称目录在线。

建表SQL通用，**不是生产铺底SQL**。生产真实seed不在V72源码包；只保留V71原数据工件供生产部署专用，不再通过POM/通用Salt目录/assembly自动复制到两套环境。生产流水线须从生产工件源取得seed，绑定仍待核实；QA不得用生产数据替代测试目录。构建前运行增量检查，若Salt staging残留V71 seed会拒绝；需要从QA构建/部署工件中移除该生产文件，不涉及删除业务数据库。

## 运行时保护

- seed内环境必须等于运行环境；PRL遇到production seed在用户数据写入前拒绝。
- 刷新状态表新增directory_environment。V71旧记录按其唯一来源标为production；新记录写真实当前环境。
- 如果QA已误导V71数据，目录会拒绝读取异环境或缺来源水位数据，明确告警，不假装空表就绪；不会自动删除、不伪改环境为prl。请先回传实际部署/导入状态，再核对处置新目录表，不动报价表。
- 报价处理继续走原路径，不等待目录；同机构合并、失败留旧规则不变。

## 增量检查与结果

本轮只使用合成身份、本机隔离PG，不导入真实生产seed、不请求生产API、不连接FIX。覆盖PRL拒绝生产seed且零写入、PRL自身seed成功、V71旧数据迁移隔离及不删数据、地址/凭据不跨环境、源码与Salt配置、原报价入口及转发。

```bash
# Python3标准库，无账号、无网络；逐例代码包含目的/输入/期望。
python3 tools/verify_qt_directory_environment.py --repo . --package cgws-salestrading-backend-V1.10.72-20261224.zip --report qt-environment.json

# 已部署数据库的只读核查：使用对应QA PG配置，不使用生产账号。
python3 tools/verify_qt_user_directory.py database --schema ficc_salestrading3 --environment prl --minimum-active 0 --report qt-directory-qa.json
```

数据库检查沿用既有psycopg2，无客户端账号。组件测试依赖既有JDK8/Maven/Common；真实PG仅用本机隔离schema。可选外部目录用例现只接受PRL目录/凭据，缺环境资料会skipped，不能算通过。

源码和模板验证、实际隔离数据库保护已验；PRL官方接口实连、Jenkins实际打包部署、生产部署和客户端未验，候选不能写成整体验收通过。请合并更正、回传QA实际状态及两套环境的凭据/生产工件绑定入口。无需回传密钥，不擅自部署生产。

需要回退时，停用目录开关并重启，或回到未含此功能的V70；QA不要回退到仍会使用生产目录的V71。两张新目录表保留待核查，不自动清空。
