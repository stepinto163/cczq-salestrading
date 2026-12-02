# 两个只读HTTPS接口

## 用户目录

- POST `/qtrade-rest/v1/common/secondary/user`
- URL：`app_id`、`format=json`、`sign_method=md5`、Unix毫秒`timestamp`、`sign`。
- 本机构body：`{"MsgType":"U48","InquireType":5}`。
- 指定机构body：`{"MsgType":"U48","InquireType":1,"OrgID":"<统一社会信用代码>"}`；也可用`InstiFullName`。脚本采用名称/代码二选一。
- 返回`code/msg/data`，成功code=0；`data.Total`必须与`data.Users`长度一致。
- 用户字段：`NickID/NickName/OwnQtNO/QNo/UserType/InstiFullName/OrgID/OrgInterBankID/DeptmtID/UserDepartmt`。
- OwnQtNO在UserType=1且InquireType=5返回；QNo为非通用字段，在类型1/2/3/4相应场景及权限下返回。空值不能直接归因为用户没有QT号。
- 文档限频2次/秒；脚本所有请求至少间隔0.55秒。

## 用户QT群

- POST `/open_api/organization/userGroup/getUserGroupList`
- URL：`appId`（不是app_id）、Unix毫秒timestamp、sign。
- body：`{"userIds":["<NickID>"]}`，每批最多20人。
- 返回`retcode/retmsg/data`，成功retcode=0；data数组的每项包含userId/groupInfoVOList。
- 群字段：groupId/groupCode/groupName/groupType；按groupId去重。手册允许2025-12-15以后新建/新加入QT群的groupCode为空。
- 文档限频20次/秒；统一使用保守串行调用即可，不需要并发压测。

## 签名和错误

Content-Type为`application/json;charset=UTF-8`。除sign外的URL参数按参数名字典序排列，以key=value&key=value连接；前面直接拼实际POST body，末尾拼`&appKey=<密钥>`；整体UTF-8编码后计算小写MD5。签名body字节与实际发送内容必须相同，不额外加分隔符或改变空白。

常见错误：1001签名失败；1002非法参数（历史秒级timestamp曾触发）；1006接口数据未开通；1008无效APP_ID/APP_KEY。HTTP200、data缺失或空值不能代表查询完成。

脚本固定主机和两个路径、验证TLS、不跟随重定向、不使用环境代理、不打印签名URL或原始错误正文。不自动重试；诊断只保留状态、哈希、字段覆盖和脱敏错误。
