# V1.10.13：DPS日志归并主日志配置更新

## 修改目的与范围
按用户要求，把QuoteSvr、NotificationSvr、QtIntakeSvr原来单独写DPS文件的正文归并到各自现有主日志，同时关闭同一事件的重复摘要，方便排查完整调用过程。
本次直接修改3个服务的源码启动control配置和Salt部署模板，共6份log4j.ini。Jenkins继续按既有流程生成运行配置，不需要手工运行Python/Bash脚本来切换。前序V1.10.12为工具包，本包V1.10.13是服务配置增量；不包含Java业务改动、客户端、数据库迁移或Common升级。

## 合并原则：如有其他冲突，以QA为准
不要整份覆盖QA的log4j.ini，不要回退QA已有路径、appender实现、滚动/保留策略、其他logger或部署修复。仅合并下列3项调整，两项additivity维持false：
log4j.logger.ficc.dps.summary=OFF
log4j.logger.ficc.dps.payload=DEBUG,file
log4j.appender.file.Threshold=DEBUG
log4j.additivity.ficc.dps.summary=false
log4j.additivity.ficc.dps.payload=false

如果QA主文件appender不叫file，使用QA实际名称等价调整。正文长度上限、主题规则、心跳开关保持QA当前值；主文件允许DEBUG可能让其他已开启的DEBUG logger也进入主文件，不擅自改变这些logger。
包内按组件提供最小git补丁及变更文件供核对，优先应用补丁；git apply --check有冲突时按以上键合并，不强制覆盖。dpsMessages旧appender定义保留，但正文不再引用它，不把两个appender指向同一物理文件。

## 依赖兼容与验证
需要已采用V1.8.6日志分流修复的Common（ficc.dps.summary / ficc.dps.payload类别）。不要只看0.1.1-SNAPSHOT文件名；本机旧QtIntake target/javalib同名包仍由原logger同时写INFO摘要与DEBUG正文，新配置不能消除该旧实现的双行。QA以实际部署依赖为准，不用本地旧jar覆盖；用附带脚本核对。

Python3.9+标准库，测试需要JDK8与服务原有javalib（Common、Log4j、ATS appender等），无需新增pip或发送整套既有测试依赖：
python3 verify_dps_main_log_config.py --config /path/to/服务配置或log4j.ini --javalib /path/to/该服务/javalib --java-home /path/to/jdk8 --report result.json
--config可多次传入；对每个服务用它自己的javalib验证。脚本拒绝同目录多个DpsPayloadLog提供者，不连接网络、不修改实际配置，只把文件输出路径重定向临时目录。

本机6份配置均经真实Common/Log4j/MDTDailyRollingFileAppender加载验证：REQUEST/REPLY/PUBLISH/PUSH各一行，正文原值保留，无重复摘要、不创建独立DPS文件、主题字节限制和心跳关闭有效、业务WARN保留。实际服务重启与网络业务全链路、QA Jenkins/生产尚未验收；这是待QA部署回归的配置包，不能把日志组件测试当完整业务验收。

## 部署及回执
QA按现有Jenkins流程重新构建配置包并部署对应服务，重启使配置生效。验证真实请求/应答/推送/FIX日志进入主文件一次，已有DPS旧文件无需删除。确认启动日志和业务告警正常。请回复合并提交、部署版本与实际日志结果；仅收到邮件不代表已验收。
回退本次配置时恢复QA原有summary、payload和主文件Threshold三项即可，不覆盖其他配置或整份回滚。

## 尚未交付和替代关系
V1.10.11 QT冲突修复仍独立有效，不随本配置包重复发送；V1.10.12工具可留存，新的默认部署无需运行它。用户已改为配置交付，之前本地完成但未发送的Bash切换脚本由本方案替代，不作为QA必需品，记录保留。
已核对前序交付以来主仓与活动backend：Common文本筛选、Quote/Notification并发性能开发仍未完成验证，继续待交付，不混入本次配置包；SQL README无关修改保留。生产CRM漏合并和QA新基线源码回传等既有待办不被本包视为解决。
