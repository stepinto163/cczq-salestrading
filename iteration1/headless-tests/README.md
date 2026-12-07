# FICC纯Python无界面功能测试

当前入口为`run.py`，全部使用Python3，不需要C#、DLL或桥接EXE。

- functional：219个典型业务用例；smoke：55例；read-only：36例。
- 完整说明：[TESTING.md](TESTING.md)。
- 先查看清单：`python run.py --profile functional --list-cases`。
- 运行：`python run.py --config config.local.json --profile smoke`。
- 依赖：`python -m pip install -r requirements.txt`。
- 测试工具自身检查：`python -X utf8 -m unittest discover -s tests -v`。

私有连接配置沿用原格式，删除旧bridge项即可；默认不写业务数据，完整功能回归须使用专用测试账户并显式allowWrites=true。

旧专项脚本已同步去除C#网关依赖，但它们是历史故障/压力排查入口，不由固定219例入口自动执行。`run_regressions.py`仍仅编排旧专项，不能代替新版主入口。跨日、主备、压力和外部FIX测试需单独安排。

当前交付为工具候选：离线验证已完成，真实服务/QA端到端仍待验证。不要把生成了测试清单当作业务已经通过。
