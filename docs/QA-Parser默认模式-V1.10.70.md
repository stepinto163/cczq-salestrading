# V1.10.70：部署默认使用Parser

这是V1.10.69的配置补充包，必须在V69之上合并；V69原包保留，不覆盖或换名。

核查发现V69的`parserCompensation.enabled=true`只表示启用功能，源码`mode`及Salt common默认仍为QT。本包把源码`config/parser-compensation.properties`和Salt `parserCompensationMode`统一为PARSER，更新两份service配置及模板注释。无Java代码、接口、DDL或前端变更。

最终配置：

```properties
# service.properties
parserCompensation.enabled=true
parserCompensation.file=./config/parser-compensation.properties
parserCompensation.reloadSeconds=10
parserCompensation.timeoutMillis=3000

# parser-compensation.properties
mode=PARSER
parserVersion=shanxi-production-4.0.6
```

模式继续10秒热加载，正在处理的消息仍用首次配置；Parser失败/超时/空结果仍整条回退QT，群消息按V69共享采用决定。只更新正常生成配置的显式默认，不修改Java缺失mode时的兼容兜底，也不强制覆盖运行环境人为配置的QT模式。

QuoteSvr此前V63的超时修复已在V69完整源码中：普通SQL30秒、恢复SQL30秒、socket读取45秒。Common不带显式配置时仍默认8秒；本包不改Common，也不再重发Quote源码。

增量Python：

```bash
python3 tools/verify_parser_default.py --repo .
# 可选，核对真实生成的配置和本次启动日志：
python3 tools/verify_parser_default.py --repo . --runtime-config /path/to/QtIntakeSvr/config --startup-log QtIntakeSvr.log
```

Python3标准库、无C#、无新增依赖；代码内逐例说明目的/输入/预期。3项源码/模板/DB预算核对通过，另核对了本机实际配置及PARSER_POLICY加载日志。模板核对只验证本次键值插入，不冒充完整Jenkins构建。

V69本机真实FIX、真实QT PRL、山证Parser及超时/群副本测试实际已使用PARSER模式；本包使仓库默认值与已测配置一致，没有重新占用QT会话。桌面页面和生产部署未验，不能把配置检查称为完整端到端或已上线。

请把V69与V70一起合入QA较新源码，再由既有部署自动化生成配置；若环境参数显式覆盖为QT，请核对是否仍有该业务需要，不能仅以enabled=true认定已走Parser。部署后日志应有`PARSER_POLICY ... state=APPLIED mode=PARSER`。冲突先保留QA较新改动并回传，不直接覆盖整个配置目录。
