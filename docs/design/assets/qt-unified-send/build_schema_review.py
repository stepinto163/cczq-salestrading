"""生成关系模型评审稿；不连接数据库，不生成或执行运行迁移。"""
from pathlib import Path
import importlib.util
import re

ASSETS = Path(__file__).resolve().parent
SOURCE = ASSETS.parent.parent / 'QT上行报价询价回价-首期设计评审-20261226.md'
TABLES = {}
FKS = []
INDEXES = []


def table(name, purpose, owner, fields, pk, unique=(), checks=()):
    columns = []
    for row in fields.strip().splitlines():
        name_, type_, required, comment = row.split('|', 3)
        columns.append((name_.strip(), type_.strip(), required.strip() == 'Y', comment.strip()))
    assert name not in TABLES
    assert len({row[0] for row in columns}) == len(columns)
    TABLES[name] = dict(purpose=purpose, owner=owner, columns=columns, pk=pk, unique=list(unique), checks=list(checks))


def fk(child, columns, parent, parent_columns, deferred=False):
    FKS.append((child, columns, parent, parent_columns, deferred))


def index(name, table_, expression, where='', method='btree'):
    INDEXES.append((name, table_, expression, where, method))


table('outbound_requests', '一次客户端请求及幂等凭据；发送、Refer、策略写操作共用，不替代messageId', 'QuoteSvr', '''
request_key|bigint|Y|内部雪花主键，不新增前端ID
environment|text|Y|部署环境；不由请求任意指定
owner_user_id|text|Y|登录STC用户ID；与环境、request_id共同界定重试
request_id|text|Y|客户端requestId原值
topic|text|Y|原请求主题，换入口不能沿用同请求号改变内容
fingerprint_version|smallint|Y|规范化规则版本；保证升级后仍能核查原请求
request_fingerprint|bytea|Y|完整输入的规范化摘要，仅用于内容一致性，不用于生成ID
request_state|text|Y|PROCESSING、COMPLETED、FAILED；不是QT发送结果
input_count|integer|Y|原输入项数，保留批量顺序及完整应答判定
created_at|timestamptz|Y|首次收到请求时间
completed_at|timestamptz|N|首次受理结果已持久保存的时间
''', ('request_key',), [('environment', 'owner_user_id', 'request_id'), ('request_key', 'environment', 'owner_user_id')], ["input_count > 0", "request_state IN ('PROCESSING','COMPLETED','FAILED')"])

table('outbound_messages', '一段确认正文×一个收件人的父消息；发送和解析当前状态', 'QuoteSvr', '''
message_id|text|Y|对外messageId，持久保存且不可变
request_key|bigint|Y|原发送请求外键；Refer请求另存，不覆盖它
input_no|integer|Y|原messages数组位置，从1开始
environment|text|Y|与原请求相同；复合外键防跨环境引用
owner_user_id|text|Y|消息所属STC用户；复合外键防串用户
owner_user_name|text|Y|发送时STC用户名快照，便于历史展示
venue|text|Y|QT；后续Venue沿用此列，不复用QT专有编号
sender_address_type|text|Y|实际本方地址类型
sender_address|text|Y|受理时确定的本方Venue账号，重启不重新选发件人
recipient_address_type|text|Y|提交的QT_NICK_ID或QT_NUMBER
recipient_address|text|Y|用户确认的收件地址；不得被刷新目录覆盖
recipient_institution_name|text|N|发送时对手机构名快照；没有CRM也可发送
recipient_contact_name|text|N|发送时对手姓名快照
recipient_credit_code|text|N|当时已知机构统一社会信用代码
recipient_crm_org_id|text|N|当时CRM机构关联，仅逻辑引用，可空
recipient_crm_contact_id|text|N|当时CRM人员关联，仅逻辑引用，可空
text_body|text|Y|用户确认的完整文本；不是JSON容器
source_quote_ids|text[]|Y|对应relatedQuoteIds；按提交顺序保存来源站内报价ID，无来源用空数组；逻辑关联
requested_valid_until|timestamptz|N|请求中是否显式给validUntilTime及其原值
valid_until_time|timestamptz|Y|按已确定规则生效的发送期限；默认值待业务定稿，不在DDL猜值
send_state|text|Y|ACCEPTED、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、REJECTED、FAILED、UNKNOWN
send_error_code|text|N|当前发送错误码
send_error_message|text|N|当前发送错误说明
venue_error_code|text|N|原QT或其他Venue错误码
elements_source|text|Y|PARSER或CLIENT；不是报价来源机构
parse_status|text|Y|PENDING、READY、EMPTY、FAILED、NOT_REQUIRED
parse_error_code|text|N|解析错误码，与发送错误分离
parse_error_message|text|N|解析错误说明
parse_business_date|date|Y|首次解析采用的业务日期，跨日恢复不得换成重试日
parse_timezone|text|Y|解析日期上下文时区；首期Asia/Shanghai
parse_attempt_count|integer|Y|已尝试解析次数，初值0
parse_next_attempt_at|timestamptz|N|后台恢复或重试时点；不作为日常轮询总线
revision|bigint|Y|父消息版本，发送、解析、Refer变化统一递增
created_at|timestamptz|Y|提交时间，对应createTime
sent_at|timestamptz|N|首次明确实际发出时间，对应sentTime
updated_at|timestamptz|Y|最近状态/要素变更时间
''', ('message_id',), [('request_key', 'input_no'), ('message_id', 'environment', 'owner_user_id')], ['input_no > 0', 'revision > 0', 'parse_attempt_count >= 0', "elements_source IN ('PARSER','CLIENT')", "parse_status IN ('PENDING','READY','EMPTY','FAILED','NOT_REQUIRED')", "send_state IN ('ACCEPTED','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN')"])
fk('outbound_messages', ('request_key','environment','owner_user_id'), 'outbound_requests', ('request_key','environment','owner_user_id'))

table('outbound_quotas', '一笔外发报价明细；对应quotes数组元素，独立于站内quotes表', 'QuoteSvr', '''
quota_id|text|Y|对外quotaId，按用户指定拼写，不叫itemId
message_id|text|Y|父消息外键，不重复存正文或收件人
quote_no|integer|Y|首次采用的组内顺序，从1开始；不作为报价ID
security_id|text|N|券码，含市场后缀；未识别保留空
side|text|N|1 Bid、2 Ofr；未知为空
quote_type|text|N|沿用现有价格类型，不混用QT的价格类型枚举
yield_type|text|N|沿用现有到期/行权收益率口径
price|numeric|N|报价数值；保留十进制精度，缺失为空，不用0或浮点数代替
quantity|numeric|N|报量原数值；保留精度，与quantity_unit共同解释
quantity_unit|text|N|WAN等原协议单位；不无声换算
currency|text|N|已知币种，未给不猜补
trade_date|date|N|该笔交易日期
settl_type|text|N|清算速度原协议值
settlement_date|date|N|明确清算日期，可与特殊清算速度并存
refer_state|text|Y|该笔撤价通知当前状态，初始NONE；不覆盖原发送结果
refer_error_code|text|N|本笔Refer错误码
refer_error_message|text|N|本笔Refer错误说明
refer_venue_error_code|text|N|本笔Venue原始错误码
created_at|timestamptz|Y|明细首次建立时间
updated_at|timestamptz|Y|该明细最近状态更新时间
''', ('quota_id',), [('message_id','quote_no'), ('quota_id','message_id')], ['quote_no > 0', "side IS NULL OR side IN ('1','2')", 'quantity IS NULL OR quantity >= 0', "refer_state IN ('NONE','PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN')"])
fk('outbound_quotas', ('message_id',), 'outbound_messages', ('message_id',))

table('outbound_refer_commands', '一次Refer请求内一个父消息的撤价范围与执行参数', 'QuoteSvr', '''
refer_key|bigint|Y|内部雪花主键，不新增对外deliveryId或groupId
request_key|bigint|Y|本次Refer请求，不是原发送请求
message_id|text|Y|原发送父消息
environment|text|Y|复合外键约束同环境
owner_user_id|text|Y|复合外键约束同用户
target_no|integer|Y|原targets数组位置，按此恢复响应顺序
selection_scope|text|Y|ALL或SELECTED；对应quotaIds省略或显式提供
valid_until_time|timestamptz|Y|本次Refer任务期限，不能套用旧消息发送期限；数值规则待定
created_at|timestamptz|Y|撤价意图持久受理时间
''', ('refer_key',), [('request_key','target_no'), ('refer_key','message_id')], ['target_no > 0', "selection_scope IN ('ALL','SELECTED')"])
fk('outbound_refer_commands', ('request_key','environment','owner_user_id'), 'outbound_requests', ('request_key','environment','owner_user_id'))
fk('outbound_refer_commands', ('message_id','environment','owner_user_id'), 'outbound_messages', ('message_id','environment','owner_user_id'))

table('outbound_refer_targets', '首次受理后固定的逐笔撤价集合，支持部分成功与重叠请求复用', 'QuoteSvr', '''
refer_key|bigint|Y|所属撤价命令外键
quota_id|text|Y|目标外发报价，不是站内quoteId
message_id|text|Y|用于复合外键，禁止将其他组的quotaId塞入本组
target_no|integer|Y|本组目标顺序，首次固定
reused_refer_key|bigint|N|复用的原执行命令；同quotaId的任务已在途/未知/成功时不另发
execution_state|text|Y|PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、REJECTED、FAILED、UNKNOWN、REUSED
error_code|text|N|本次目标执行错误码
error_message|text|N|本次目标执行错误说明
venue_error_code|text|N|原Venue错误码
created_at|timestamptz|Y|目标集合固定时间
updated_at|timestamptz|Y|该执行结果更新时间
''', ('refer_key','quota_id'), [('refer_key','target_no'), ('refer_key','quota_id','message_id')], ['target_no > 0', 'reused_refer_key IS NULL OR reused_refer_key <> refer_key', "(execution_state = 'REUSED') = (reused_refer_key IS NOT NULL)", "execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN','REUSED')"])
fk('outbound_refer_targets', ('refer_key','message_id'), 'outbound_refer_commands', ('refer_key','message_id'))
fk('outbound_refer_targets', ('quota_id','message_id'), 'outbound_quotas', ('quota_id','message_id'))
fk('outbound_refer_targets', ('reused_refer_key','quota_id'), 'outbound_refer_targets', ('refer_key','quota_id'))
index('uq_refer_inflight', 'outbound_refer_targets', 'quota_id', "execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN')")

table('outbound_request_results', '冻结首次返回的逐项受理结果；重试不能用后来状态冒充首次结果', 'QuoteSvr', '''
request_key|bigint|Y|客户端请求外键
environment|text|Y|与请求及所引用消息相同
owner_user_id|text|Y|与请求及所引用消息相同
result_no|integer|Y|首次响应行顺序，从1开始
input_no|integer|Y|原messages/targets输入项位置
message_id|text|N|已识别或已建立的消息；格式错误时可空
quota_id|text|N|Refer逐笔结果目标；发送受理结果为空
result_code|text|Y|首次逐项业务码
result_message|text|Y|首次逐项说明
accepted_state|text|N|首次受理返回的发送状态或Refer状态
accepted_revision|bigint|N|首次发送受理返回的父revision
error_field|text|N|拒绝的字段名
error_value|text|N|被拒绝的业务字段值，不保存凭据
result_policy_id|text|N|策略写请求首次返回的policyId
result_policy_version|bigint|N|策略写请求返回版本
result_policy_revision|bigint|N|策略写请求返回并发版本
result_updated_at|timestamptz|N|策略写请求首次返回时间
created_at|timestamptz|Y|首次响应落库时间
''', ('request_key','result_no'), checks=['result_no > 0 AND input_no > 0', 'quota_id IS NULL OR message_id IS NOT NULL', 'result_policy_version IS NULL OR result_policy_id IS NOT NULL'])
fk('outbound_request_results', ('request_key','environment','owner_user_id'), 'outbound_requests', ('request_key','environment','owner_user_id'))
fk('outbound_request_results', ('message_id','environment','owner_user_id'), 'outbound_messages', ('message_id','environment','owner_user_id'))
fk('outbound_request_results', ('quota_id','message_id'), 'outbound_quotas', ('quota_id','message_id'))

table('outbound_events', '状态变化事实及后台输出恢复依据；不存整个消息JSON快照', 'QuoteSvr', '''
event_key|bigint|Y|内部雪花主键，非全局业务排序锁
message_id|text|Y|父消息
quota_id|text|N|Refer明细变化时填写；父状态变化为空
source_attempt_key|bigint|N|引起本次变化的实际发送；初始受理/解析变化为空
source_receipt_key|bigint|N|引起本次变化的已关联回执；超时等本地变化为空
environment|text|Y|与消息相同，支持按用户补消息
owner_user_id|text|Y|事件归属用户
user_sequence|bigint|Y|同用户/环境的有序流水，后台批量分配，不跨用户竞争
message_revision|bigint|Y|该事件提交后的父版本
change_no|integer|Y|同一父版本内变更顺序，从1开始
event_type|text|Y|SEND_STATE、PARSE_STATE、QUOTA_CREATED、REFER_STATE
previous_state|text|N|该状态域原值
new_state|text|N|该状态域新值
error_code|text|N|该次变化的错误码
error_message|text|N|该次变化的说明
venue_error_code|text|N|该次原Venue错误
occurred_at|timestamptz|Y|业务变化时间
output_state|text|Y|PENDING或PUBLISHED；指内部可靠输出，不是客户已读
published_at|timestamptz|N|输出完成时间
''', ('event_key',), [('environment','owner_user_id','user_sequence'), ('message_id','message_revision','change_no')], ['user_sequence > 0 AND message_revision > 0 AND change_no > 0', 'source_receipt_key IS NULL OR source_attempt_key IS NOT NULL', "event_type IN ('SEND_STATE','PARSE_STATE','QUOTA_CREATED','REFER_STATE')", "output_state IN ('PENDING','PUBLISHED')"])
fk('outbound_events', ('message_id','environment','owner_user_id'), 'outbound_messages', ('message_id','environment','owner_user_id'))
fk('outbound_events', ('quota_id','message_id'), 'outbound_quotas', ('quota_id','message_id'))

table('venue_send_attempts', 'QtIntake拥有的一次实际上行尝试；原发送或一次Refer，固定发送内容和QT关联', 'QtIntake', '''
attempt_key|bigint|Y|内部雪花主键，不增加前端ID
message_id|text|Y|本次物理发送只对应一个父消息/收件人
refer_key|bigint|N|Refer发送时填写，原发送为空
operation_type|text|Y|SEND或REFER
attempt_no|integer|Y|原发送或本Refer命令内的尝试顺序
environment|text|Y|与父消息一致
owner_user_id|text|Y|与父消息一致
venue|text|Y|QT或未来Venue
session_name|text|Y|实际FIX会话标识，不含密码
venue_business_date|date|Y|Venue消息号唯一范围所用业务日
venue_message_id|text|Y|QT的18044，不能与FICC messageId混淆
venue_operation_no|integer|Y|QT的18217；同批新增撤改递增
protocol_message_type|text|Y|QT首期U41
trans_type|text|Y|实际上行18045；文字ref仍是N，不能伪装Z
sender_address|text|Y|本次实际本方Venue账号
recipient_address_type|text|Y|本次实际使用的寻址类型
recipient_address|text|Y|实际接收地址；与用户提交原地址分别保留
text_body|text|N|实际发送正文；Refer生成后固定，恢复不重新拼接
valid_until_time|timestamptz|Y|这次操作生效的发送期限
attempt_state|text|Y|PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、REJECTED、FAILED、UNKNOWN
error_code|text|N|本次尝试错误码
error_message|text|N|本次尝试错误说明
raw_outbound|text|N|实际原始FIX应用报文，仅审计；不含登录报文或凭据
created_at|timestamptz|Y|发送意图持久化时间，必须在外部发送前
sent_at|timestamptz|N|实际发出时间；未知窗口不可补造
ack_at|timestamptz|N|最近有效回执时间
updated_at|timestamptz|Y|最近处理时间
''', ('attempt_key',), [('attempt_key','message_id'), ('attempt_key','refer_key','message_id'), ('attempt_key','environment','venue','session_name'), ('environment','venue','session_name','venue_business_date','venue_message_id','venue_operation_no')], ["(operation_type='SEND' AND refer_key IS NULL) OR (operation_type='REFER' AND refer_key IS NOT NULL)", 'attempt_no > 0 AND venue_operation_no > 0', "attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN')"])
fk('venue_send_attempts', ('message_id','environment','owner_user_id'), 'outbound_messages', ('message_id','environment','owner_user_id'))
fk('venue_send_attempts', ('refer_key','message_id'), 'outbound_refer_commands', ('refer_key','message_id'))
index('uq_send_attempt_no', 'venue_send_attempts', 'message_id, attempt_no', "refer_key IS NULL")
index('uq_refer_attempt_no', 'venue_send_attempts', 'refer_key, attempt_no', "refer_key IS NOT NULL")

table('venue_refer_attempt_targets', '物理Refer报文与逻辑逐笔目标的多对多关系，分派部分ACK', 'QtIntake', '''
attempt_key|bigint|Y|实际发送尝试
refer_key|bigint|Y|所属撤价命令，与attempt一致
quota_id|text|Y|该报文实际覆盖的明细
message_id|text|Y|复合外键确保全部来自同一原消息
venue_client_quote_id|text|N|未来原生撤价已取得的18031；TEXT未取得时为空，不伪造
''', ('attempt_key','quota_id'))
fk('venue_refer_attempt_targets', ('attempt_key','refer_key','message_id'), 'venue_send_attempts', ('attempt_key','refer_key','message_id'))
fk('venue_refer_attempt_targets', ('refer_key','quota_id','message_id'), 'outbound_refer_targets', ('refer_key','quota_id','message_id'))

table('venue_receipts', '每次收到的原始业务回执；重复/冲突/未关联回执都留事实', 'QtIntake', '''
receipt_key|bigint|Y|内部雪花主键
attempt_key|bigint|N|已关联的物理发送；未匹配时为空保留核查
environment|text|Y|实际接收环境
venue|text|Y|实际Venue
session_name|text|Y|实际FIX会话
venue_business_date|date|N|可确定的消息业务日；不猜跨日归属
venue_message_id|text|N|18044原值
venue_operation_no|integer|N|18217原值，缺失保留空
protocol_message_type|text|Y|U29、Reject等实际消息类型
fix_sequence|bigint|N|FIX 34，辅助审计，不能单独当业务唯一ID
result_code|text|N|11251原值，不将部分失败压成总失败
match_state|text|Y|MATCHED、UNMATCHED、AMBIGUOUS
apply_state|text|Y|PENDING、APPLIED、DUPLICATE、CONFLICT；事实保存与状态应用分离
raw_inbound|text|Y|完整原始业务回执，未知字段留作证据，不替代结构化列
received_at|timestamptz|Y|实际接收时间
applied_at|timestamptz|N|合并到业务状态的时间
''', ('receipt_key',), [('receipt_key','attempt_key')], checks=["(match_state='MATCHED') = (attempt_key IS NOT NULL)", "match_state IN ('MATCHED','UNMATCHED','AMBIGUOUS')", "apply_state IN ('PENDING','APPLIED','DUPLICATE','CONFLICT')"])
fk('venue_receipts', ('attempt_key','environment','venue','session_name'), 'venue_send_attempts', ('attempt_key','environment','venue','session_name'))
fk('outbound_events', ('source_attempt_key','message_id'), 'venue_send_attempts', ('attempt_key','message_id'))
fk('outbound_events', ('source_receipt_key','source_attempt_key'), 'venue_receipts', ('receipt_key','attempt_key'))

table('venue_receipt_details', '回执循环组逐项结构化；保留失败目标、报价ID、处理/聊天错误区别', 'QtIntake', '''
receipt_key|bigint|Y|原始回执外键
detail_no|integer|Y|回执循环组中的原顺序，从1开始
routing_type|integer|N|216原值，56/ALL不展开成猜测的账号
routing_id|text|N|217原值
venue_client_quote_id|text|N|18031原值；未匹配到本方明细也保留
venue_quote_id|text|N|回执若带Venue报价ID则原样保存
error_type|integer|N|18218：1报价处理失败，2报价更新但聊天发送失败；缺省为空
error_message|text|N|58原说明
''', ('receipt_key','detail_no'), checks=['detail_no > 0'])
fk('venue_receipt_details', ('receipt_key',), 'venue_receipts', ('receipt_key',))

table('outbound_policies', '用户策略身份及当前版本指针；不用stream，不参与已发送消息重新匹配', 'QuoteSvr', '''
policy_id|text|Y|对外策略ID
environment|text|Y|策略所属环境
owner_user_id|text|Y|策略所属用户
current_version|bigint|Y|当前已提交配置版本
revision|bigint|Y|并发修改版本；删除也递增
created_at|timestamptz|Y|首次创建时间
updated_at|timestamptz|Y|最近保存/删除时间
deleted_at|timestamptz|N|逻辑删除时间；不物理删除历史
''', ('policy_id',), [('policy_id','environment','owner_user_id')], checks=['current_version > 0 AND revision > 0'])

table('outbound_policy_versions', '不可变策略配置快照；回滚复制旧配置生成新版本', 'QuoteSvr', '''
policy_id|text|Y|策略身份外键
version|bigint|Y|该策略内递增版本
name|text|Y|当时策略名称
enabled|boolean|Y|当时是否启用
effective_time|timestamptz|N|前端选择策略时使用的生效时间
restored_from_version|bigint|N|回滚来源历史版本，普通保存为空
created_by|text|Y|本次配置维护者
created_at|timestamptz|Y|版本建立时间
''', ('policy_id','version'), checks=['version > 0', 'restored_from_version IS NULL OR restored_from_version < version'])
fk('outbound_policy_versions', ('policy_id',), 'outbound_policies', ('policy_id',))
fk('outbound_policy_versions', ('policy_id','restored_from_version'), 'outbound_policy_versions', ('policy_id','version'))
fk('outbound_policies', ('policy_id','current_version'), 'outbound_policy_versions', ('policy_id','version'), True)
fk('outbound_request_results', ('result_policy_id','environment','owner_user_id'), 'outbound_policies', ('policy_id','environment','owner_user_id'))
fk('outbound_request_results', ('result_policy_id','result_policy_version'), 'outbound_policy_versions', ('policy_id','version'))

table('outbound_policy_scopes', '适用范围的多值条件；有明确列，不用scope JSON或任意键值袋', 'QuoteSvr', '''
policy_id|text|Y|所属策略
version|bigint|Y|所属不可变版本
condition_no|integer|Y|该版本中的条件行序号
security_id|text|N|券码条件
bond_type|text|N|债券类型条件
crm_contact_id|text|N|交易员条件，外部逻辑引用
crm_org_id|text|N|机构条件，外部逻辑引用
market|text|N|市场条件
side|text|N|方向条件
''', ('policy_id','version','condition_no'), checks=['condition_no > 0', 'num_nonnulls(security_id,bond_type,crm_contact_id,crm_org_id,market,side) = 1'])
fk('outbound_policy_scopes', ('policy_id','version'), 'outbound_policy_versions', ('policy_id','version'))

table('outbound_policy_template_parts', 'templateParts按顺序展开，字段片段与固定文字分列', 'QuoteSvr', '''
policy_id|text|Y|所属策略
version|bigint|Y|所属不可变版本
part_no|integer|Y|模板片段顺序，从1开始
part_type|text|Y|FIELD或TEXT
field_name|text|N|FIELD时的协议字段名，由前端解释
text_value|text|N|TEXT时的固定文字，按原值保存
''', ('policy_id','version','part_no'), checks=['part_no > 0', "(part_type='FIELD' AND field_name IS NOT NULL AND text_value IS NULL) OR (part_type='TEXT' AND field_name IS NULL AND text_value IS NOT NULL)"])
fk('outbound_policy_template_parts', ('policy_id','version'), 'outbound_policy_versions', ('policy_id','version'))

table('crm_venue_links', 'CRM与Venue账号关联；不要求发送前必须有CRM，不改已有QT别名目录', 'CRM关联维护流程', '''
link_key|bigint|Y|内部雪花主键
environment|text|Y|严格区分PRL与生产
venue|text|Y|QT或未来其他Venue
address_type|text|Y|QT关联优先以稳定NickID记录；其他地址由现有目录互转
address|text|Y|Venue账号原值，不存凭据
institution_credit_code|text|N|当时已知机构信用代码
crm_org_id|text|N|CRM机构ID，仅逻辑引用
crm_contact_id|text|N|CRM人员ID，仅逻辑引用
link_status|text|Y|CANDIDATE、CONFIRMED、REVOKED
evidence_source|text|Y|目录/人工等关联依据类别
evidence_ref|text|N|可追溯的依据编号，不存完整敏感日志
valid_from|timestamptz|Y|关联有效起点
valid_to|timestamptz|N|有效终点，当前有效为空
revision|bigint|Y|并发维护版本
created_by|text|Y|建立者
updated_by|text|Y|最近维护者
created_at|timestamptz|Y|建立时间
updated_at|timestamptz|Y|最近修改时间
''', ('link_key',), checks=['crm_org_id IS NOT NULL OR crm_contact_id IS NOT NULL', 'valid_to IS NULL OR valid_to >= valid_from', 'revision > 0', "link_status IN ('CANDIDATE','CONFIRMED','REVOKED')"])
index('uq_crm_venue_current', 'crm_venue_links', 'environment, venue, address_type, address', "link_status='CONFIRMED' AND valid_to IS NULL")

index('ix_msg_owner_time', 'outbound_messages', 'environment, owner_user_id, (COALESCE(sent_at,created_at)) DESC, message_id DESC')
index('ix_msg_owner_state', 'outbound_messages', 'environment, owner_user_id, send_state, (COALESCE(sent_at,created_at)) DESC, message_id DESC')
index('ix_quota_security', 'outbound_quotas', 'security_id, message_id, quota_id')
index('ix_msg_source_quotes', 'outbound_messages', 'source_quote_ids', method='gin')
index('ix_refer_message', 'outbound_refer_commands', 'message_id, created_at DESC')
index('ix_refer_target_quota', 'outbound_refer_targets', 'quota_id, created_at DESC')
index('ix_parse_recovery', 'outbound_messages', 'parse_next_attempt_at, message_id', "parse_status IN ('PENDING','FAILED')")
index('ix_send_recovery', 'venue_send_attempts', 'attempt_state, updated_at, attempt_key', "attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN')")
index('ix_receipt_match', 'venue_receipts', 'environment, venue, session_name, venue_business_date, venue_message_id, venue_operation_no')
index('ix_receipt_recovery', 'venue_receipts', 'received_at, receipt_key', "apply_state='PENDING'")
index('ix_event_recovery', 'outbound_events', 'environment, owner_user_id, user_sequence', "output_state='PENDING'")
index('ix_policy_owner', 'outbound_policies', 'environment, owner_user_id, updated_at DESC', 'deleted_at IS NULL')
index('ix_crm_reverse', 'crm_venue_links', 'crm_org_id, crm_contact_id, environment, venue')


def validate():
    assert len(TABLES) == 16
    assert 'outbound_message_sources' not in TABLES
    assert ('source_quote_ids', 'text[]') in [(c[0], c[1]) for c in TABLES['outbound_messages']['columns']]
    for name,t in TABLES.items():
        names={c[0] for c in t['columns']}
        assert set(t['pk']) <= names
        assert all(set(u)<=names for u in t['unique'])
        assert all(c[1] not in ('json','jsonb') for c in t['columns'])
        assert all(c[2] for c in t['columns'] if c[0] in t['pk'])
    for child,cols,parent,refcols,_ in FKS:
        c={row[0]:row[1] for row in TABLES[child]['columns']}
        p={row[0]:row[1] for row in TABLES[parent]['columns']}
        assert len(cols)==len(refcols)
        assert tuple(refcols) in [TABLES[parent]['pk'], *TABLES[parent]['unique']]
        assert all(c[x]==p[y] for x,y in zip(cols,refcols)), (child,parent)
    # 对照已定明细协议，除派生字段外必须有物理列，不能藏进通用payload。
    quota_fields = {'quotaId':'quota_id','securityId':'security_id','side':'side','quoteType':'quote_type','yieldType':'yield_type','price':'price','quantity':'quantity','quantityUnit':'quantity_unit','tradeDate':'trade_date','settlType':'settl_type','settlementDate':'settlement_date','referState':'refer_state'}
    assert set(quota_fields.values()) <= {c[0] for c in TABLES['outbound_quotas']['columns']}
    assert all(not any(word in c[0] for word in ('payload','extras')) for t in TABLES.values() for c in t['columns'])


def generate_sql():
    sql=['-- QT上行关系模型评审稿：不是运行迁移，不接入启动/Jenkins。',
         '-- ficc_schema必须来自部署db.schema；没有默认业务schema，不创建schema。',
         '-- 下述为psql标识符变量语法；仅评审，末尾ROLLBACK。不包含凭据、测试铺底或既有表变更。', 'BEGIN;']
    q=lambda text: "'"+text.replace("'","''")+"'"
    for name,t in TABLES.items():
        lines=[f'    {n} {typ}'+(' NOT NULL' if required else '') for n,typ,required,_ in t['columns']]
        lines += ['    PRIMARY KEY ('+', '.join(t['pk'])+')']
        lines += ['    UNIQUE ('+', '.join(u)+')' for u in t['unique']]
        lines += ['    CHECK ('+check+')' for check in t['checks']]
        sql += ['','CREATE TABLE :"ficc_schema".'+name+' (',',\n'.join(lines),');',f'COMMENT ON TABLE :"ficc_schema".{name} IS '+q(t['purpose']+'；写入方：'+t['owner'])+';']
        sql += [f'COMMENT ON COLUMN :"ficc_schema".{name}.{n} IS {q(comment)};' for n,_,_,comment in t['columns']]
    for i,(child,cols,parent,refcols,deferred) in enumerate(FKS,1):
        sql += [f'ALTER TABLE :"ficc_schema".{child} ADD CONSTRAINT fk_uplink_{i:02d}',
                '    FOREIGN KEY ('+', '.join(cols)+f') REFERENCES :"ficc_schema".{parent} ('+', '.join(refcols)+')',
                '    ON UPDATE NO ACTION ON DELETE NO ACTION'+(' DEFERRABLE INITIALLY DEFERRED' if deferred else '')+';']
    for name,tab,expression,where,method in INDEXES:
        assert method in ('btree', 'gin')
        sql += [f'CREATE {"UNIQUE " if name.startswith("uq_") else ""}INDEX {name} ON :"ficc_schema".{tab} USING {method} ({expression})'+(' WHERE '+where if where else '')+';']
    # PostgreSQL不自动为引用方建索引；为尚无左前缀覆盖的FK补索引。
    for i,(child,cols,_,_,_) in enumerate(FKS,1):
        t=TABLES[child]
        keys=[t['pk'], *t['unique']]
        if not any(tuple(k[:len(cols)])==tuple(cols) for k in keys):
            sql += [f'CREATE INDEX ix_uplink_fk_{i:02d} ON :"ficc_schema".{child} ('+', '.join(cols)+');']
    sql += ['','-- 仅供审阅；运行迁移须另行评审并真实验证。','ROLLBACK;','']
    (ASSETS/'schema-review.sql').write_text('\n'.join(sql),encoding='utf-8')


def generate_dictionary():
    intro='''## 9. 关系表设计与ER图

**业务字段展开为明确列，不使用JSON/JSONB保存正文之外的业务结构。** relatedQuoteIds直接保存到消息表的source_quote_ids TEXT[]列，不再另建来源关联表；quotes、Refer目标、回执循环组、策略范围和模板片段暂保留明细表，待逐项评审。原始FIX仅以TEXT保留审计证据，已知业务字段同时提取成列；不使用任意key/value表替代字段设计。

全部新表位于部署配置指定的FICC schema，不写死schema名、不改STC/DM/IBOR。首期假设QuoteSvr与QtIntake使用同一FICC数据库，分别拥有自己的表和写权限，以便建立真实外键；跨进程仍传异步命令/事件，不靠业务请求查表或数据库轮询通讯。未来拆数据库时，将跨服务物理外键替换为可靠事件校验，不能保留一条不可实现的跨库FK。

当前草案共16张表：业务记录7张、Venue发送与回执4张、策略4张、CRM关联1张。本次只落实已确认的来源表取消，其他表的合并与改名仍在逐项讨论。真正的前端业务ID仍只有messageId、quotaId等已定字段；request_key、refer_key、attempt_key、receipt_key、event_key只是内部关联主键，不增加前端协议。

### ER关系：业务台账

![业务台账ER图](assets/qt-unified-send/er-business.svg)

实线表示数据库外键，父端1、子端0..N；下图展示主要关系，所有复合外键和可空关系以字段表及DDL为准。requestId只在环境＋用户范围内唯一；messageId与quotaId全局唯一。关联外部对象的虚线不是数据库FK。

### ER关系：实际发送与回执

![实际发送及回执ER图](assets/qt-unified-send/er-venue.svg)

一个物理报文首期只对应一个父消息/收件人。多券Refer可覆盖多个quotaId，使用关联表保存，ACK才能准确分配。未关联回执也保留：attempt_key为空，不能随便归到最近一次请求。状态事件通过source_attempt_key/source_receipt_key直接查回触发它的发送与回执，不靠时间猜测；复合外键约束回执属于该次发送、该次发送属于该消息。物理发送的内部ID不是重新引入对外deliveryId。

### ER关系：策略及CRM

![策略及CRM关联ER图](assets/qt-unified-send/er-policy.svg)

策略各版本不可变；新建在一个事务插入主表、版本和明细，current_version的外键延迟到提交检查。回滚复制旧配置生成新版本，删除只写deleted_at。scope同维度多值取并集，不同维度取交集；空范围不额外限制，具体字段值沿现有客户端字典。当前sendDefaults尚未定义有效字段，保持空对象，不先造JSON列或猜测30分钟默认值；其参数确认后增加明确列及迁移。

### 逐表字段

下表“必填”指数据库NOT NULL；空值表示未知/未发生，不用空字符串、0或当前时间伪造。业务ID使用TEXT，内部雪花键用BIGINT，金额/收益率/报量用NUMERIC，日期用DATE，时间用带时区TIMESTAMPTZ。已有协议的枚举保持原值；这些是设计类型，不代表已经完成兼容验收。

'''
    chunks=[intro]
    for i,(name,t) in enumerate(TABLES.items(),1):
        chunks += [f'#### {i}. {name}\n',f'{t["purpose"]}。写入方：{t["owner"]}。\n',
                   '主键：'+', '.join(t['pk'])+'。'+(' 唯一键：'+'；'.join('('+', '.join(u)+')' for u in t['unique'])+'。' if t['unique'] else '')+'\n',
                   '| 列 | 类型 | 必填 | 业务含义 |','|---|---|---|---|']
        chunks += [f'| {n} | {typ} | {"是" if req else "否"} | {comment} |' for n,typ,req,comment in t['columns']]
        chunks += ['']
        related=[(cols,parent,refcols) for child,cols,parent,refcols,_ in FKS if child==name]
        if related:
            chunks += ['外键：'+'；'.join('('+', '.join(cols)+') → '+parent+'('+', '.join(refcols)+')' for cols,parent,refcols in related)+'。\n']
    chunks += ['''### 约束、事务与状态归属

1. **不允许跨组撤价。** refer_targets同时以(refer_key,message_id)关联命令、以(quota_id,message_id)关联报价；物理Refer目标再以attempt/refer/message复合键关联。只检查quotaId存在是不够的。请求、消息和Refer命令另用environment＋owner_user_id复合外键限制串用户/环境；数据库FK不替代接口权限校验。
2. **重叠撤价只执行一次。** 每个quotaId最多一条PENDING/DISPATCHING/AWAITING_RESULT/UNKNOWN实际执行目标，数据库部分唯一索引是后台保护；同消息有序内存处理是主协调机制。新请求引用原目标时保存REUSED及reused_refer_key，引用必须指向同quotaId的实际执行记录，不形成复用链/循环。原目标成功或未知不另发；明确未发出且允许重试才创建下一次attempt。复用记录只负责请求追溯，不重新驱动发送。
3. **受理与恢复。** 异步事务保存请求、父消息、sendQuote明细、来源关联、冻结的逐项受理结果及初始事件；提交后返回ACCEPTED。send的解析恢复信息在messages中，同事务建立；无须另建JSON任务表。Refer事务保存命令、固定目标、首次逐笔结果和状态变化，提交后派发。QtIntake另在外发前提交attempt与目标映射。数据库写失败不受理，外部写入前后不确定窗口仍按UNKNOWN处理。
4. **当前状态和历史分开。** messages/quotas保存查询用当前状态，events追加已提交变化事实，request_results冻结第一次应答。QtIntake只写attempts/receipts，不直接修改EMS消息状态；回执应用通过有序事件由QuoteSvr合并，消息版本、明细状态及events在同一后台事务提交。重复回执留证据但不重复改变业务状态；迟到回执按attempt关联，不覆盖后续尝试。
5. **推送不用读回整条JSON。** 事务完成通知带已提交的内存变化给VMS；按View取当前页明细并推送。events用于有限保留期内的补拉/故障恢复，主链路不先落表再轮询。重启或补拉时用事件明确列、固定正文和明细快照重建；如缺失历史或客户端版本不连续，重建视图，不把最新快照冒充某个历史版本。用户流水沿现有每用户模型，不引入全局序号锁。
6. **派生字段不重复保存。** canRefer及不可用原因按权限、发送与Refer状态计算，不按询价语义限制；分页totalCount、组内汇总、显示时间COALESCE(sent_at,created_at)从明确列计算。消息级共享字段仅存一次；每笔quota不复制原文和收件人。消息/明细的未来人工纠错仍需另定版本规则，本轮不默默改变首次固定快照。

### 索引与查询路径

| 查询/后台动作 | 索引/路径 |
|---|---|
| 请求重试 | outbound_requests(environment,owner_user_id,request_id)唯一键；请求主题及内容摘要复核 |
| 本人发送列表、时间排序 | messages(environment,owner_user_id,COALESCE(sent_at,created_at) DESC,message_id DESC)；常用状态筛选另设前缀索引 |
| 消息分组与单笔操作 | messages主键、quotas(message_id,quote_no)唯一键及quota_id主键 |
| 券码查发送记录 | quotas(security_id,message_id,quota_id)，先过滤消息归属；精确匹配用B-tree，现有“包含匹配”不能声称同样走该索引，数据量大时另评估pg_trgm及执行计划 |
| 反查来源报价 | messages.source_quote_ids的GIN索引，使用数组包含条件@>；当日/历史详情通过既有接口鉴权读取 |
| Refer与回执追溯 | 命令message_id＋时间、目标quota_id＋时间；attempts的环境/Venue/会话/业务日/18044/18217唯一键；receipt保留重复，不用该键去掉原始证据 |
| 待完成恢复 | 解析、发送、待应用回执、待发布事件使用部分索引；仅启动/故障恢复分批读入有界工作集 |
| 策略与CRM查询 | 策略owner＋updated_at；CRM按地址唯一当前确认关联及反向CRM索引；参考目录启动全量/后台刷新 |

DDL同时为引用方补必要FK索引，避免清理父表时全表扫描。未完成任务、UNKNOWN及其关联证据不按日切删除；历史保留期尚未确定，本轮不自动清理。所有FK采用NO ACTION，不级联删除发送历史；确定保留范围后后台按实际外键依赖逆序分批归档/删除，例如先处理引用回执的事件，才能清理回执与发送尝试，复用Refer目标也须先处理引用者。来源对象或CRM记录失效不影响外发历史存在。

### 外部关联为何不建物理FK

- source_quote_ids可能定位站内当日报价、待确认报价或历史报价；当前quotes表并非这些对象永久统一父表。使用PostgreSQL原生TEXT[]按提交顺序保存，缺省为空数组，数组元素不建普通FK；沿用原本的逻辑引用，通过既有权限接口查询。它不同于外发明细quotaId，不据此自动撤销来源报价。
- CRM人员/机构属于外部参考源，QT目录会后台替换、停用，现有qt_user_directory按机构/账号管理。发送保存实际地址和当时名称快照，不强制REFERENCES这些易变目录；否则目录失效会阻碍历史留存或无CRM发送。
- crm_venue_links是关联事实，QT_NUMBER/NickID互转继续复用现有qt_user_directory，不复制另一份账号全集。候选可以多条，当前CONFIRMED且valid_to为空的同环境/Venue/地址仅一条；人员和机构关系由CRM维护流程校验。

[查看带逐列中文注释、主外键及索引的SQL评审稿](assets/qt-unified-send/schema-review.sql)。只生成设计，不连接数据库、不自动建表、不改现有业务schema。物理DDL执行、冷热数据量、保留期限及真实并发/恢复验证须在实施阶段完成。

''']
    section='\n'.join(chunks)
    current=SOURCE.read_text('utf-8')
    # 必须匹配整行章标题，不能将“#### 10. 第十张表”误当下一章。
    start_match = re.search(r'^## 9\. 关系表设计与ER图\s*$', current, re.M)
    end_match = re.search(r'^## 10\. 待确认与验收\s*$', current, re.M)
    assert start_match and end_match and start_match.start() < end_match.start()
    start = start_match.start()
    end = end_match.start()
    SOURCE.write_text(current[:start]+section+current[end:],encoding='utf-8')


def diagrams():
    spec=importlib.util.spec_from_file_location('schema_diagram',ASSETS.parent/'venue-inquiry-draft01/build_review.py')
    base=importlib.util.module_from_spec(spec); spec.loader.exec_module(base); base.ASSETS=ASSETS
    d=base.Diagram(1880,1120,'ER 1 · 外发业务台账','父端1 → 子端0..N。图示主关系；复合外键防跨消息、跨用户和跨环境，完整约束见SQL。')
    def box(x,y,title,lines): d.box(x,y,540,155,title,lines,title_size=19)
    box(30,130,'outbound_requests · 请求',['PK request_key','UQ environment＋owner＋request_id','主题、内容摘要、处理状态'])
    box(660,130,'outbound_messages · 消息',['PK message_id / FK request_key','一收件人＋一段原文','发送状态 / 解析状态 / revision'])
    box(1290,130,'outbound_quotas · 报价',['PK quota_id / FK message_id','券、方向、价、量、清算均为列','逐笔Refer当前状态'])
    box(30,465,'outbound_request_results · 首次应答',['PK request_key＋result_no','FK message_id / quota_id（可空）','首次逐项代码、状态、版本'])
    box(660,465,'outbound_refer_commands · 撤价命令',['PK refer_key / FK request_key、message_id','整组或选中、期限、输入顺序','内部主键不新增前端ID'])
    box(1290,465,'outbound_refer_targets · 固定目标',['PK refer_key＋quota_id','复合FK绑定同message_id','执行状态；重叠请求复用原目标'])
    d.box(660,800,540,155,'站内当日 / 历史报价（已有）',['不新增来源关联表','message.source_quote_ids保存来源ID','仅逻辑引用，不绑定日切生命周期'],color='#758398',dashed=True,title_size=19)
    box(1290,800,'outbound_events · 变化事实',['PK event_key / FK message_id、quota_id','每用户流水、父版本、状态前后值','已提交输出及恢复状态'])
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(300,285),(300,465)],'1 → N',(315,357))
    d.arrow([(930,285),(930,465)],'1 → N',(945,357))
    d.arrow([(1560,285),(1560,465)],'1 → N',(1575,357))
    d.arrow([(1200,540),(1290,540)],'1 → N',(1212,503))
    d.arrow([(570,230),(610,230),(610,400),(800,400),(800,465)],'请求1 → N命令',(625,365))
    d.arrow([(700,285),(635,285),(635,875),(660,875)],'source_quote_ids逻辑关联',(405,733),dashed=True,color='#758398')
    d.arrow([(1200,250),(1240,250),(1240,875),(1290,875)],'消息1 → N事件',(1260,709))
    d.text(32,1025,'来源报价及CRM、QT目录仅逻辑引用；后台事务写入，不让热路径查库或持全局锁等待。',18)
    d.save('er-business')
    d=base.Diagram(1880,1090,'ER 2 · Venue实际发送与回执','QtIntake写物理发送与回执；QuoteSvr写业务状态。首期同库物理FK，跨进程只传异步命令/事件。')
    box(30,130,'outbound_messages / refer_commands',['既有父消息与撤价命令','FK检查同message_id','原发送refer_key为空'])
    box(660,130,'venue_send_attempts · 物理发送',['PK attempt_key / FK message_id、refer_key','18044＋18217＋会话＋日期唯一','实际地址、正文、发送状态、FIX原文'])
    box(1290,130,'venue_receipts · 回执原件',['PK receipt_key / FK attempt_key可空','U29结果码、关联/应用状态','原始回执TEXT；重复与未知也保存'])
    box(660,525,'venue_refer_attempt_targets · 覆盖集合',['PK attempt_key＋quota_id','FK attempt＋refer＋message','每次报文实际覆盖哪几笔'])
    box(30,525,'outbound_refer_targets · 业务目标',['PK refer_key＋quota_id','一个目标可有明确允许的后续尝试','未知结果不能自动新发'])
    box(1290,525,'venue_receipt_details · 循环组',['PK receipt_key＋detail_no','路由对象、18031、18218、58分列','部分失败逐笔关联，不能全成/全败'])
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(930,285),(930,525)],'1 → N（仅Refer）',(950,375))
    d.arrow([(570,600),(660,600)],'1 → N',(582,564))
    d.arrow([(1560,285),(1560,525)],'1 → N',(1578,375))
    d.box(260,835,1360,120,'outbound_events · 状态变化追溯',['FK source_receipt_key＋source_attempt_key → receipt；FK attempt＋message → 实际发送','receipt → attempt → 实际目标集合；18031匹配保存的映射，无法唯一关联保留待核查'],title_size=20)
    d.arrow([(1770,285),(1860,285),(1860,790),(1450,790),(1450,835)],'回执1 → N状态变化',(1570,756))
    d.save('er-venue')
    d=base.Diagram(1880,1000,'ER 3 · 策略配置与CRM关联','策略参数展开为不可变版本及明细；发消息不依赖策略的当前版本，不把配置与运行状态混在一起。')
    box(30,130,'outbound_policies · 策略',['PK policy_id','owner / current_version / revision','逻辑删除，不删历史'])
    box(660,130,'outbound_policy_versions · 版本',['PK policy_id＋version / FK policy_id','name、enabled、effective_time','回滚生成新版本；保留来源版本'])
    box(1290,130,'outbound_policy_template_parts',['PK policy_id＋version＋part_no','FK策略版本','FIELD字段名 / TEXT固定文字'])
    box(660,505,'outbound_policy_scopes · 范围',['PK policy_id＋version＋condition_no','FK策略版本；一行一个明确维度值','券、债类、人员、机构、市场、方向分列'])
    box(30,505,'crm_venue_links · 身份关联',['PK link_key','环境＋Venue＋地址类型＋地址','CRM机构/人员、状态、证据及有效期'])
    d.box(1290,505,540,155,'已有目录 / CRM / 站内报价',['qt_user_directory继续做QT账号互转','CRM、source_quote_ids是逻辑引用','不绑定外部删除生命周期'],color='#758398',dashed=True,title_size=19)
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(930,285),(930,505)],'1 → N',(946,372))
    d.arrow([(700,130),(700,105),(300,105),(300,130)],'current_version反向FK，提交时检查',(308,83))
    d.arrow([(300,660),(300,750),(1550,750),(1550,660)],'逻辑关联，不建立外部物理FK',(690,718),dashed=True,color='#758398')
    d.text(32,885,'模板/范围变化不回写已发送文本。sendDefaults未定参数不预造JSON列；确认后增加明确字段。',18)
    d.save('er-policy')


validate()
generate_sql()
generate_dictionary()
diagrams()
print(f'关系模型：{len(TABLES)}表、{sum(len(t["columns"]) for t in TABLES.values())}列、{len(FKS)}外键；仅静态检查与文档生成，未执行DDL。')
