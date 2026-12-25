# Qt接收账号缺失丢弃 V1.10.75

前序V1.10.74（UID1321041547）；本轮用户明确改变处置规则：接收QT账号没有有效STC映射时，结束本条，不等待后台补关联。

- Parser父消息缺映射：移入既有discarded终止归档，退出内存pending索引，不调用Parser、不创建报价；重启和同事件重放不自动恢复。
- QT直接路径明确查不到映射、群路由/Quote明确返回QT_OWNER_UNAVAILABLE同样终止。已冻结归属的既有请求仍沿用原决定，不重新分配；网络超时/目录异常未被当成映射缺失丢弃。
- WARN含`receiverQtAccount`、`requestId`、`traceId`、`receiptId`、群ID/群号和原QT报价ID。接收原始档案仍按原机制异步保存。典型：`INBOX state=DISCARDED reason=RECEIVER_MAPPING_MISSING receiverQtAccount=<实际接收QT号> ...`。
- Parser暂时不能接受任务仍保留，单独标记`PARSER_CAPACITY_UNAVAILABLE`，不再硬编码QT_OWNER_UNAVAILABLE；暂缓日志也带实际QT账号。此轮不改变既有容量重试调度/文件Inbox模型。

无配置、DDL或前端变更。包含完整Qt组件源码、相对V74补丁和增量Python；沿用V74的Common/父POM/运行配置。不要删除生产Inbox或数据库，不重新激活discarded中的旧报价。V74缓存/重复展开修复完整保留。

## 验证及运行

35项回归通过（零失败、零跳过）：缺映射终止及日志、重启重放、队列满保留、群去重/原归属/顺序/恢复。首轮测试因旧处置断言仍要求failed以及新单测信封缺parserVersion失败，按明确新语义修正断言、补齐测试信封后通过；没有为真实FIX手工补上游结果。

真实本机FIX→QtIntake→接收档案PG/Inbox：两条未知账号终止；两条已映射账号遇1字节测试预算保持pending；5次FIX接收均存档；真实Qt进程重启并重放未知账号事件不复活。Parser和Quote业务请求为0正是本次负向预期；本轮不把它描述为完整正向山证/报价链路，后者V74已验。测试专用预算和FIX配置恢复，服务停止。

```text
python tools/verify_qt_expansion_reuse.py unmapped --maven <mvn路径> --java-home <JDK8路径>
```

Python3标准库，无C#，调用随源码提供的具备注释Java用例；需要V74已有Maven依赖/父POM/Common，不需要客户端账号或生产数据库。测试独立临时目录、512MiB堆及240秒进程树超时；本次35项无需PG连接。打包可用`mvn -Dmaven.test.skip=true package`，既有父POM硬编码skipTests=false且fork30秒，不能把普通全套自动测试超时隐瞒成通过。QA合并/部署/验收待回邮，未部署生产。
