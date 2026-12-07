# V1.10.27 测试工具修正与逐例说明

本包是V1.10.25测试工具的增量，不改服务、前端、Core或数据库配置，不需要部署Java服务。发布序列前序为V1.10.26；工具适用基线为V1.10.25，QA已报告合并a861b8a4。V1.10.26机构匹配失败记录交付独立保留，不被本工具包替代。

## 改动

1. 净价/全价创建不再继承默认yieldType；主动构造的非法字段仍保留，允许测试服务端校验。
2. YY：200仍为SPECULATIVE_GRADE，210/220为HIGH_RISK。企业性质按已核对Core默认契约4/5→Other，999未定义，不猜成Other。若QA存在覆盖映射，请回传实际映射差异，不能为测试通过修改业务配置。
3. Unrefer六要素测试先检查真实机构/联系人ID，缺失先BLOCKED，不先造错误报价。两个创建响应六个键必须非空且一致。
4. 搜索原来叠加securityId IN全部样本和EQ首券，同字段OR扩大范围，足以解释owner搜索多9条。现在已有显式券条件不再加全样本IN，仍拒绝超出本轮券范围。
5. 全部219项展开测试目的、输入、预期和前提，源码注释、--list-cases、report.json/md均可查看；新增用例无说明立即报错。失败证据增加实际条件、期望/实际集合和Parser原始解析结果。

## 合并与运行

保留V1.10.25工具目录，把包内headless-tests增量合并到仓库iteration1/headless-tests。manifest列出每文件原版/更新哈希；如QA有修改请人工合并，不覆盖本地配置。无C#，共享依赖及配置继续使用V25的Python原生GW、run.py、requirements.txt；不需要另发完整套件。

必须使用原QA环境、两个不同专用账户和真实DM样本；testCounterparty填写真实institutionId、contactId且联系人属于机构。不要把密码或ID占位示例当成有效配置，不改真实返回值补齐前提。

在headless-tests目录依次运行：

```text
python -X utf8 -m unittest discover -s tests -v
python -X utf8 run.py --profile functional --list-cases
python -X utf8 run.py --config config.local.json --profile read-only --run-id QA-V11027-READONLY
python -X utf8 run.py --config config.local.json --profile smoke --run-id QA-V11027-SMOKE
python -X utf8 run.py --config config.local.json --profile functional --run-id QA-V11027-FUNCTIONAL
```

后三步按顺序逐次执行；read-only检查环境，smoke后检查cleanup再继续functional，不能直接并行运行。只读时allowWrites=false，写测试须明确allowWrites=true。原run-id已存在时用新唯一名称，不能覆盖结果。maxQuotes=32、串行及父进程看门狗保持原值。219项是计划数，不是通过数。历史/审计保留，非生产无痕测试。增量9项工具检查在tests/test_qa_regressions.py，完整工具自测共39项。

## 验证与待办

本机39项工具自测通过，包括本机回环TCP；语法/清单说明检查通过。初次回环网络受权限限制失败，授权本机网络后通过。本机GW连接拒绝、QA GW/DB超时，未进行真实业务重跑。用户已明确由QA在原环境重跑；不是已验收版本，没有生产/并发/UI验证。

发行人和Parser断言未放宽，其他未定位失败同样保留。QA请回传三份report.json/md、cleanup.json、samples.json，以及失败caseId对应的脱敏实际请求/应答、DM样本与Core映射；不要发密码、token或完整敏感日志。缺少正反样本、CRM前提时保持BLOCKED，不改PASS。待回邮后逐项核销12个旧失败及18个旧阻塞，不预期它们自动全部通过。
