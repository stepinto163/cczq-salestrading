# DPS日志合并脚本 V1.10.12

Python3.9+标准库，Linux和Windows均可；无新增pip依赖。本次只交付工具，未修改现有服务配置或自动重启服务。

预览：
python3 merge_dps_logs.py "$ATS_ROOT/stc"

执行：
python3 merge_dps_logs.py "$ATS_ROOT/stc" --apply

也可指定单个log4j.ini或多个源码/部署模板目录。默认主日志appender叫file；不同名称使用--main-appender。扫描目录下log4j.ini，仅处理有ficc.dps或dpsMessages声明的配置，跳过无关STC配置；先检查所有文件，再开始写入。

效果：DPS正文DEBUG,file；additivity=false防止重复写；summary=OFF关闭重复摘要；主文件Threshold=DEBUG允许正文。主日志中原本已启用的其他DEBUG logger也可能因此输出，脚本不改变它们的级别。正文长度/心跳仍按原payload-log.properties；不更改请求数据、正文值、滚动策略或已有日志文件。
不把所有服务写到同一文件：每个服务的DPS进入它自己的主日志。不拼接历史DPS文件，不删除旧日志；闲置dpsMessages定义保留，不把两个appender指向同一文件。

备份：每次实际修改生成log4j.ini.dps-backup-时间戳；重复执行无变化不新建备份。恢复示例：
python3 merge_dps_logs.py --restore /path/log4j.ini.dps-backup-20261203-150000-123456
恢复前也备份当前配置。修改/恢复后按原部署流程重启对应服务。没有修改服务源代码或数据库。

现场修改可能在下一次Jenkins部署被模板覆盖。需要长期保留时，对对应源码control及salt-formula/files/control目录运行同一脚本，再按现有流程提交部署，不要求手工补example文件。

增量回归：
python3 test_merge_dps_logs.py
若要验证真实Log4j输出：
python3 test_merge_dps_logs.py --java-home /path/to/jdk8 --log4j-jar /path/to/log4j-1.2.17.jar
两个Python脚本放同目录，测试不修改真实部署配置。无Java参数时会明确跳过真实输出测试。

本机六项通过，含实际Java/Log4j写出主日志：业务WARN和DPS正文各一次、摘要不输出、没有创建独立DPS文件；重复执行、备份恢复字节、重复键、默认预览也通过。已对当前Quote/Notification/QtIntake/Parser配置只读预览。未重启实际服务，QA部署后的真实请求/应答/推送日志尚未验收。

前序V1.10.11/163 UID1321041329。此包是工具增量，不替代该QtIntake修复包，无Java产品改动或客户端源码。前一任务Common/Quote/Notification尚未验证的性能开发保持待交付。
