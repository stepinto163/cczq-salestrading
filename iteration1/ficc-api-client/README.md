# FICC Python 3 接口调用工具

**新版入口：** 用户明确要求单文件交互控制台，现使用`python ficc_console.py`，直接输入账号与请求，无C#/.NET/DLL/请求文件依赖。详见[交互控制台说明](README-console.md)。下面保留V1.10.3文件式工具用法作历史兼容，不是新版的运行要求。

无GUI，通过与STP相同的网关、账号和密码登录，按`service + topic + JSON body`发送请求。服务/topic不设白名单，适用于现有DPS请求应答接口；不是HTTP客户端，不能用REST URL替代topic。不需要启动STP，不需要数据库连接。

Python部分仅使用标准库，无需pip安装。运行环境为Windows x64、Python 3.9及以上、.NET Framework 4.7.2及以上。DPS SDK通过随包`bridge/Cgws.Ficc.GatewayBridge.exe`及DLL调用；这部分复用原V1.10.1测试桥接，没有修改同事客户端源码。仅复制一个.py而不提供SDK桥接不能连DPS。

## 1 登录并查字典

解压完整包，在工具目录打开PowerShell。以下`127.0.0.1:28600`是本机示例，QA请填写与客户端相同的网关地址/端口，账号使用自己的测试账号。

```powershell
python -X utf8 ficc_api.py --host 127.0.0.1 --port 28600 --username test2 --request examples/dictionary.json --output responses/dictionary.json
```

程序提示`Password:`时输入密码。响应完整保存为UTF-8 JSON，包含`Code/Msg/requestId/Data`，不截断、不替换业务字段。省略`--output`则在终端显示完整响应。状态/耗时写标准错误，不混入JSON标准输出。

`examples/dictionary.json`完整内容：

```json
{
  "service": "QuoteSvr",
  "topic": "ficc.quote.dictionary.query",
  "body": {}
}
```

这是工具请求描述：只有`body`进入业务请求正文，`service/topic`由DPS SDK传输。行情字典改用`examples/price-dictionary.json`；它比报价字典多`mode`。只取几个字典可用`examples/selected-dictionaries.json`；`names`只缩减dictionaries，不缩减filterFields。地区目录来自运行服务的Core快照。

## 2 完整过滤示例

```powershell
python -X utf8 ficc_api.py --host 127.0.0.1 --port 28600 --username test2 --request examples/filter.json --output responses/quotes.json
```

完整请求：

```json
{
  "service": "QuoteSvr",
  "topic": "ficc.quote.query",
  "body": {
    "ownerScope": "VISIBLE",
    "status": ["ACTIVE"],
    "limit": 50,
    "filter": {
      "conditions": [
        {"field": "bondSearchText", "operator": "CONTAINS", "value": "邮储"},
        {"field": "institutionName", "operator": "CONTAINS", "value": "证券"},
        {"field": "ownerSearchText", "operator": "CONTAINS", "value": "颜"},
        {"field": "issuerRating", "operator": "IN", "value": ["AAA", "AA+"]},
        {"field": "issueYear", "operator": "BETWEEN", "value": [2022, 2026]},
        {"field": "quoteType", "operator": "EQ", "value": "1"},
        {"field": "bidPrice", "operator": "BETWEEN", "value": [1.0, 3.5]}
      ]
    }
  }
}
```

含义：当前账号可见的有效报价，同时满足券名包含邮储、对手机构包含证券、归属人姓名包含颜、主体评级AAA或AA+、发行年份2022至2026、以收益率报价且Bid收益率1%至3.5%。这些文字仅作示例，改成目标环境实际值；空列表也是合法结果。

不同字段AND，同字段多条条件OR，BETWEEN两端包含。年份范围必须是一条BETWEEN，不能拆两条GTE/LTE。`bidPrice`为原报价数值，配合`quoteType="1"`才表示收益率。`ownerScope="VISIBLE"`仍遵守登录账号权限，不代表绕过权限查询全公司。

先验证单券可见性可用`examples/filter-simple.json`。历史报价用`examples/history-filter.json`，调整fromDate/toDate；历史查询用当前资料筛选、历史冻结资料展示。协议具体值以dictionary返回及当前接口文档为准。

## 3 任意服务接口

直接指定服务/topic，不需要添加代码：

```powershell
python -X utf8 ficc_api.py --host 127.0.0.1 --port 28600 --username test2 --service QuoteSvr --topic ficc.quote.dictionary.query --json '{}'
python -X utf8 ficc_api.py --host 127.0.0.1 --port 28600 --username test2 --service NotificationSvr --topic ficc.notification.query --json '{"limit":10}'
python -X utf8 ficc_api.py --host 127.0.0.1 --port 28600 --username test2 --service FiccBaseSvr --topic ficc.reference.sync --json '{"PageNum":1,"PageSize":10}'
```

Windows不同Shell对嵌套引号处理有差异，复杂正文优先`--body-file body.json`或`--request request.json`，不要复制CMD的`cd /d`到PowerShell。

`--batch requests.json`可在一次登录中顺序调用多个接口；文件为多个`{service,topic,body}`的数组。返回为响应数组，业务错误停止后续请求，配合`--output`每完成一个请求就保存已有结果。批量并非事务，不回滚已完成请求，不提供前一响应变量替换。view.open等需后续复用ID的流程可通过下面Python API显式编排。

```python
from getpass import getpass
from ficc_api import FiccClient, default_bridge

with FiccClient(default_bridge(), timeout=30) as client:
    client.login("127.0.0.1", 28600, "test2", getpass("Password: "))
    result = client.request("QuoteSvr", "ficc.quote.dictionary.query", {})
    print(result)
```

请求未提供requestId时自动生成，已有值保持不变。不自动翻页、不自动重试。写接口会实际改变业务数据；超时无法判断服务端是否执行，先核对结果再决定是否重发。原始业务错误响应也会输出/保存。

仅请求应答；订阅监听、HTTP桥接、Swagger/元数据发现按用户要求延期，本版未实现。可调用现有接口，不代表工具绕过授权或保证所有服务就绪。

## 4 配置与退出码

- `--bridge`：已有桥接exe路径；默认随包bridge，再尝试同仓headless-tests已构建目录。
- `--timeout`：每次操作超时，默认30秒，最大300；Python额外3秒处理进程通信。超时关闭该会话。
- `--password-stdin`：自动化时从标准输入读取一行密码；默认交互输入。工具不保存密码、不输出登录sid。
- `--output`：响应文件，重复使用同一路径会覆盖；需要保留历史请更换文件名。
- 退出0：请求成功；1：连接/输入/工具错误；2：业务响应错误（完整响应保留）；130：用户中断。仅识别顶层Code；批量业务API的内部逐项结果仍需调用方检查。

## 5 增量测试和依赖

单元测试只用Python标准库：

```powershell
python -m unittest discover -s tests -p test_client.py -v
```

真实接口测试复用V1.10.1的`gateway`和`accounts.trader`配置，不使用数据库：

```powershell
python -X utf8 tests/test_live.py --config ../headless-tests/config.local.json --report responses/live-check.json
```

也可新建本地配置，仅包含`{"gateway":{"host":"实际地址","port":28600,"timeoutSeconds":30},"accounts":{"trader":{"username":"账号","password":"密码"}}}`。配置不随包。测试读取现有数据，不造报价；过滤样例成功但空集不等于全量筛选正确性验收。真实调用覆盖两种字典、names裁剪、普通/组合/历史筛选、非法字段错误以及CLI保存文件。无需GUI测试。

桥接构建源仍为`headless-tests/bridge/GatewayBridge.cs`，本包的`bridge/GatewayBridge.cs`为同一份原件；SDK基线复用V1.10.1已交付依赖。源码包有构建脚本，便携运行包含已构建exe与SDK依赖；不含STP或插件源码。
