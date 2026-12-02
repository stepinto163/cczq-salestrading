# 当前本机上下文（不含凭据）

- 文档目录：`D:/workspace/greatewall/qtrade/查询接口`。
- 用户定义：`【接口定义】二级-用户信息查询【Https】V1.0.3.xls`；签名/请求：`【Solution】腾讯企点QTrade API手册通用版_二级_用户信息查询【Https】V1.0.0.pdf`。
- 群文档：`3_1 腾讯企点QTrade API手册_拉取用户QT群信息列表V1.1.0.docx`。
- FIX文档在`D:/workspace/greatewall/qtrade/接口文档 (2)/接口文档/现券`，逐笔报价解析下行手册定义18003/18004/18006/18058。
- 本项目记录入口`D:/workspace/greatewall/qtrade/docs/task-memos/INDEX.md`；FICC统一索引`D:/workspace/greatewall/ficc/ficc/docs/task-memos/INDEX.md`。仅按用户既有授权同步stepinto163/cczq-salestrading的codex/work-records文档分支，不发布产品分支。
- 当前机构长城证券股份有限公司，信用代码91440300192431912U。生产appid曾验证107100239，PRL曾为107090227；实际任务以当前配置为准。技能不含密钥，也不默认保存密钥。

## 2026-12-02验证事实

- 生产56用户；群20/20/16三批覆盖56人，49有群/7空群、2400关系/560群。它们是历史快照，不是未来固定预期。
- 13:20类型5取得56个非空唯一OwnQtNO，13:21类型1权限重查QNo仍空。
- **13:51:32类型1重查，QNo全部返回：56非空、56唯一，与OwnQtNO按NickID逐一匹配56/56。** 旧空值不是当前接口限制。
- PRL查询4用户，核对11月17日15:29真实历史FIX：4报文/1不同发送人的18058等于NickID，两个收件18004等于各自OwnQtNO，姓名一致。只验证此PRL样本，生产FIX未实收核对。
- 历史日志选段：`D:/workspace/greatewall/ficc/ficc/.tmp/qa-source-mail-20261117/qt-group-identity-fix-private.txt`。只在任务授权范围内读取必要字段，不上传原始报文或个人映射。
