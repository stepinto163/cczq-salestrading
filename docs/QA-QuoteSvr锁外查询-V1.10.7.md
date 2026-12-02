# V1.10.7 QuoteSvr历史与直接报价查询锁外执行

前序：V1.10.6，163收件UID1321041316，后端84e9803a。仅更新QuoteSvr，不改前端、Common、NotificationSvr或BondSearch Core；依赖已交付V1.10.6的Common及HikariCP 3.4.5。

## 改动

- `ficc.quote.query`在共享锁内捕获一次报价及分组引用，锁外筛选、排序、投影；删除原来重复筛选。分页只编码当前页，游标保留固定报价版本，仍按用户/会话/主题验证。
- `ficc.quote.history.search`及`ficc.quote.history.query`使用独立只读连接，不再占用报价业务锁或写事务连接。每请求独占REPEATABLE READ事务，返回后回滚并归还；查询异常不能回滚写事务。
- 保留筛选、权限、日期范围、旧limit/cursor和新数字分页协议。资料版本、存储重连代次或日期变化时拒绝返回混合版本结果。
- 新增`history.readPool.maximum=4`，同时提交源码config及Salt模板。范围1至16；等连接最多3秒，SQL最多8秒，空闲回收60秒、连接寿命10分钟。复用既有DBPool解析后的地址/账号；连接建立后显式设置db.schema、上海时区和超时，避免URL的currentSchema覆盖。无建表迁移，无需提高JVM堆。
- 仍保留短时快照捕获、游标注册、写事务和视图增量维护锁；不是整个QuoteSvr无锁化。

## 自动化回归

包内`tests/read_query_regression.py`放到已交付的headless-tests目录，与`cgws_ficc_tests`同级。共享database.py/transport.py沿用V1.10.1版本，未变化所以不重复发送；仍需既有DPS SDK桥接程序及Python3、psycopg2。使用现有私有config.local.json（网关地址、trader/observer两不同账号、DM和FICC只读连接、bridge路径、allowWrites=true）。不发送凭据。

```powershell
python read_query_regression.py --config config.local.json --report read-query-result.json --state read-query-cleanup.json
```

每次使用新的state文件名。脚本从真实DM及CRM选取样本，经真实网关创建/确认少量报价，测试分页期间修改、游标隔离、历史分页/撤价/错误后写入，最后通过接口清理报价并恢复提醒设置。异常退出需按state核对清理；不可直接覆盖旧state重跑。

Java隔离数据库用例：ReadQueryIsolationTest验证实际SQL阻塞时共享锁可用、慢筛选期间写事务可提交、只读失败隔离、REPEATABLE READ和游标稳定。运行FICC_TEST_PG_URL/USER/PASSWORD需指向本地测试数据库；创建独立随机ficc_read_test_*模式，结束删除。整个QuoteSvr测试排除RequestParserTest（该旧用例直连QA地址）。

## 验证状态

具体最终结果见随包evidence。曾在真实接口发现URL模式覆盖导致历史查询1099，已修正并加入currentSchema=public冲突测试；随后又发现首次归还连接会回滚初始化SET，已改为初始化自动提交、每请求独立开启事务，并增加连续借还5次验证；此前失败记录保留。另两次脚本失败为误用未支持contactId筛选及末页空游标省略，已按现有协议修正，未改产品协议。

本轮无需UI测试，QA尚未合并/部署/验收。按用户要求，**先发送本包，再执行10000条报价/30独立用户锁竞争测试**；该容量测试不是本包已通过事项，完成后另发真实结果。目标主要接口P95≤1秒、QuoteSvr最大堆不超过4GB，本机仍3GB。

最终本机结果：QuoteSvr 116项组件测试通过；read_query_regression.py真实网关45项通过，既有geography_code_regression.py 84项通过，清理错误均为0。最终部署应用JAR与本次构建一致。
