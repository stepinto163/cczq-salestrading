# FICC单文件交互控制台（V1.10.4）

只需要`ficc_console.py`和Python 3.9及以上。使用Python标准库直接连接GW TCP端口；不需要C#、.NET、DLL、STP、pip依赖或请求文件。Windows已实测，其他操作系统尚未验收。

## 启动

```powershell
python -X utf8 ficc_console.py
```

按提示输入网关地址、TCP端口、用户名、密码。默认本机地址127.0.0.1、端口28600；QA按客户端实际地址填写。密码默认隐藏输入，不保存。登录一次后连续操作，不必每次重新输入账号。

也可以预填连接信息：

```powershell
python -X utf8 ficc_console.py --host 127.0.0.1 --port 28600 --username test2
```

`--gzip on`为当前FICC本机已验证端口；若QA端口明确使用未压缩协议，指定`--gzip off`。这与GW端口配置对应，不能根据报文是否较大猜测。`--tls`仅用于明确启用TLS的端口，本轮未验证TLS部署。

## 查字典，不需要文件

登录成功后直接输入：

```text
ficc> dictionary
```

调用QuoteSvr的`ficc.quote.dictionary.query`，显示完整响应。行情字典输入`price-dictionary`。工具不截断或替换返回值；完整地区目录会很长，可用终端滚动条查看。需要保存时再输入`save dictionary.json`，保存是可选动作。

## 完整过滤示例

```text
ficc> use filter
ficc> show
ficc> send
```

`use filter`只加载内置样例并显示请求，不会发送。样例为QuoteSvr的`ficc.quote.query`，ownerScope=VISIBLE、状态ACTIVE，同时按券名含邮储、机构含证券、归属人名含颜、评级AAA/AA+、发行年份2022至2026、收益率报价、Bid收益率1至3.5筛选。条件之间不同字段AND，同字段OR，范围用一条BETWEEN。按环境实际数据修改文字；空结果仍可能是正常结果。

修改正文直接输入`edit`并粘贴JSON，最后单独输入一个点：

```text
ficc> edit
json> {
json>   "ownerScope": "VISIBLE",
json>   "limit": 50,
json>   "filter": {
json>     "conditions": [
json>       {"field":"securityId","operator":"EQ","value":"2228017.IB"},
json>       {"field":"issueYear","operator":"BETWEEN","value":[2022,2026]}
json>     ]
json>   }
json> }
json> .
ficc> send
```

`json>`是程序提示，不要粘贴提示文字本身。`/cancel`取消编辑；JSON错误不会覆盖之前的有效请求。

## 调用任意现有DPS请求应答接口

```text
ficc> call
Service [QuoteSvr]: QuoteSvr
Topic [ficc.quote.query]: ficc.quote.dictionary.query
json> {"names":["issuerRating","region","city"]}
json> .
```

也可分别用`service NotificationSvr`、`topic ficc.notification.query`、`edit`、`send`设置请求。可以调用写接口；工具不会自动重发或回滚。超时后关闭连接，写请求是否已生效需核对再操作。

`examples`列出全部六个内置样例；`use history-filter`加载历史筛选；`last`重新显示上次响应；`help`显示命令；`exit`退出。所有内置样例在同一个.py内，不读取旁边的examples目录。

这是请求应答控制台，不提供HTTP/REST、订阅面板或Swagger元数据查询；元数据按用户要求延期。旧`ficc_api.py`及V1.10.3包保留作追溯，新版独立运行无需它们。

## 原始代码来源

直接复用用户已有`D:/workspace/greatewall/stc/dps-api-java/python/gateway_api.py`。原文件SHA256：`3a99b671b3af6db072ee0c8c499e8d0cc2a388bf15c8ad3e7fe284d01e8847a8`。原传输代码完整内嵌在单文件开头，上游仓库不修改；FICC控制台适配在文件末尾。

沿用20字节大端帧头、会话与序列号、CONNECT/SEND/HEARTBEAT、gzip、serverName/method/content原协议。适配层自动补FICC requestId，校验登录结果，修正控制台空闲时socket读超时、EOF等待请求未唤醒和请求超时后的清理；不是另造协议。TLS/订阅等原有库能力保留，但不因保留代码就宣称本轮已经验收。

## 本次增量回归

```powershell
python -m unittest discover -s tests -p test_console.py -v
python -X utf8 tests/test_console_live.py --config <已有V1.10.1测试配置> --report console-live.json
```

单元回归只需Python，使用本机回环socket。真实回归仅读取配置gateway/accounts.trader，不需要数据库；它将唯一.py复制到空目录，通过控制台stdin输入连接信息、命令和JSON，验证字典、组合/历史筛选、修改正文、非法JSON恢复及12秒空闲后请求。配置和业务响应不随包。

本机8项回环测试及7项真实检查通过；无业务写入。真实测试含6次控制台请求和一次空闲后请求。筛选允许空集合，本测试验证调用工具，不代表所有业务筛选功能验收；QA运行待回传。
