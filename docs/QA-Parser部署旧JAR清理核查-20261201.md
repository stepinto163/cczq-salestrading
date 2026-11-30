# ParserSvr Jenkins旧运行包清理核查与修改要求

用户要求Parser参照QuoteSvr清理旧部署产物。当前活动Parser源码iteration1/cgws-ficc-parsersvr无Jenkinsfile，也无完整Salt部署模板；不能臆造完整pipeline覆盖QA配置。

已确认QuoteSvr当前Jenkinsfile：preCommands先stop成功，再rm -f清理运行目录javalib/*.jar；并非删除全部服务目录。目的是避免旧新依赖共存，配置、数据、日志保留。

## QA请执行

1. 回传Parser当前Jenkinsfile、提交/分支和相关Salt部署模板，确认Jenkins真实使用的文件，以及targetFolder、解包层级和运行目录。
2. 在Parser现有deployInfo.QA.preCommands中，沿用QuoteSvr顺序：source环境→停止ParserSvr→清理旧javalib/*.jar→由流水线解包→原postCommands启动。停服失败不得继续清理；不能只在postCommands启动前删除JAR，否则会删掉刚解压的新包。
3. 若Parser的实际targetFolder与QuoteSvr同为/opt/sumscope/stc、解包目录为ParserSvr，则具体替换为：

```groovy
preCommands: 'source ~/.bash_profile && cd ~/scripts && ./stop ParserSvr && rm -f -- /opt/sumscope/stc/ParserSvr/javalib/*.jar',
```

若实际目录不同，必须使用核实后的Parser真实路径，不照抄/opt路径。不要把上述片段覆盖为整个Jenkinsfile。保留现有library、主机、打包资源、服务配置与postCommands；不要删除配置、数据或日志目录。

4. 核对本机/QA真实运行classpath与部署目录一致，部署后Parser主JAR和各依赖不存在多版本残留；验证停服失败短路、解包内容完整、初始化READY及V1.9.2原文识别两个入口。若原包原本依赖旧目录残留资源，先补齐包内资源，不能删完才发现无法启动。
5. 回邮最终diff、合并提交、构建/部署证据及回归结果。当前仅确认QuoteSvr策略与本地Parser文件缺失，未修改QA、未运行Jenkins、未验收。

前序交付V1.9.3已发送；本说明不是新发布版本、不复用旧包，也不表示V1.9.2/3已经在QA部署。
