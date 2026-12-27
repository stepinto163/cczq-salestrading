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


table('quote_send_requests', '一次客户端请求及幂等凭据；发送、Refer、策略写操作共用，不替代messageId', 'QuoteSvr', '''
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
response|jsonb|N|第一次完整协议应答；处理完成时保存，此后不覆盖。仅为幂等重试快照，不作业务查询数据源
''', ('request_key',), [('environment', 'owner_user_id', 'request_id'), ('request_key', 'environment', 'owner_user_id')], ["input_count > 0", "request_state IN ('PROCESSING','COMPLETED','FAILED')", "request_state = 'PROCESSING' OR (response IS NOT NULL AND completed_at IS NOT NULL)"])

table('quote_send_messages', '一段确认正文×一个收件人的父消息；发送和解析当前状态', 'QuoteSvr', '''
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
send_state|text|Y|ACCEPTED、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、PARTIAL、REJECTED、FAILED、UNKNOWN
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
''', ('message_id',), [('request_key', 'input_no'), ('message_id', 'environment', 'owner_user_id')], ['input_no > 0', 'revision > 0', 'parse_attempt_count >= 0', "elements_source IN ('PARSER','CLIENT')", "parse_status IN ('PENDING','READY','EMPTY','FAILED','NOT_REQUIRED')", "send_state IN ('ACCEPTED','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN')"])
fk('quote_send_messages', ('request_key','environment','owner_user_id'), 'quote_send_requests', ('request_key','environment','owner_user_id'))

table('quote_send_details', '一笔外发报价明细；对应quotes数组元素，独立于站内quotes表', 'QuoteSvr', '''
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
''', ('quota_id',), [('message_id','quote_no'), ('quota_id','message_id')], ['quote_no > 0', "side IS NULL OR side IN ('1','2')", 'quantity IS NULL OR quantity >= 0', "refer_state IN ('NONE','PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN')"])
fk('quote_send_details', ('message_id',), 'quote_send_messages', ('message_id',))

table('quote_send_refers', '每笔撤价目标一行，同请求共用request_key；请求范围与逐笔结果合并保存', 'QuoteSvr', '''
refer_key|bigint|Y|本笔撤价记录内部主键，不增加前端ID
request_key|bigint|Y|本次Refer请求，幂等及首次应答由请求记录负责
input_no|integer|Y|原targets数组位置，从1开始
message_id|text|Y|目标所在原消息
quota_id|text|Y|目标外发报价，不是站内quoteId
environment|text|Y|与请求及消息同环境
owner_user_id|text|Y|与请求及消息同用户
target_no|integer|Y|该输入项内固定的目标顺序
selection_scope|text|Y|ALL或SELECTED；仅留痕原选择方式，实际范围以本次已保存行集合为准
valid_until_time|timestamptz|Y|本次撤价期限，同输入项各行一致；不沿用旧发送期限
reused_refer_key|bigint|N|直接引用同quotaId的原实际执行记录，不形成复用链
execution_state|text|Y|PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、PARTIAL、REJECTED、FAILED、UNKNOWN、REUSED
error_code|text|N|本笔执行错误码
error_message|text|N|本笔执行错误说明
venue_error_code|text|N|原Venue错误码
created_at|timestamptz|Y|目标集合固定并持久受理时间
updated_at|timestamptz|Y|本笔最近处理时间
''', ('refer_key',), [('request_key','input_no','quota_id'), ('request_key','input_no','target_no'), ('refer_key','quota_id'), ('refer_key','quota_id','message_id','request_key','input_no')], ['input_no > 0 AND target_no > 0', "selection_scope IN ('ALL','SELECTED')", 'reused_refer_key IS NULL OR reused_refer_key <> refer_key', "(execution_state='REUSED') = (reused_refer_key IS NOT NULL)", "execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN','REUSED')"])
fk('quote_send_refers', ('request_key','environment','owner_user_id'), 'quote_send_requests', ('request_key','environment','owner_user_id'))
fk('quote_send_refers', ('message_id','environment','owner_user_id'), 'quote_send_messages', ('message_id','environment','owner_user_id'))
fk('quote_send_refers', ('quota_id','message_id'), 'quote_send_details', ('quota_id','message_id'))
fk('quote_send_refers', ('reused_refer_key','quota_id'), 'quote_send_refers', ('refer_key','quota_id'))
index('uq_refer_inflight', 'quote_send_refers', 'quota_id', "execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN')")

table('quote_send_events', '状态变化事实及后台输出恢复依据；不存整个消息JSON快照', 'QuoteSvr', '''
event_key|bigint|Y|内部雪花主键，非全局业务排序锁
message_id|text|Y|父消息
quota_id|text|N|Refer明细变化时填写；父状态变化为空
source_attempt_key|bigint|N|引起本次变化的实际发送；初始受理/解析变化为空
source_receipt_key|bigint|N|引起本次变化的ACK编号；本地变化为空
source_receipt_detail_no|integer|N|对应回执行；整体ACK引起变化时指第1行，逐笔结果指实际明细行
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
''', ('event_key',), [('environment','owner_user_id','user_sequence'), ('message_id','message_revision','change_no')], ['user_sequence > 0 AND message_revision > 0 AND change_no > 0', 'source_receipt_key IS NULL OR source_attempt_key IS NOT NULL', '(source_receipt_key IS NULL) = (source_receipt_detail_no IS NULL)', "event_type IN ('SEND_STATE','PARSE_STATE','QUOTA_CREATED','REFER_STATE')", "output_state IN ('PENDING','PUBLISHED')"])
fk('quote_send_events', ('message_id','environment','owner_user_id'), 'quote_send_messages', ('message_id','environment','owner_user_id'))
fk('quote_send_events', ('quota_id','message_id'), 'quote_send_details', ('quota_id','message_id'))

table('quote_send_records', 'QtIntake拥有的一次实际上行尝试；原发送或一次Refer，固定发送内容和QT关联', 'QtIntake', '''
attempt_key|bigint|Y|内部雪花主键，不增加前端ID
message_id|text|Y|本次物理发送只对应一个父消息/收件人
request_key|bigint|Y|本次发送或Refer的客户端请求
input_no|integer|Y|原messages或targets输入位置
operation_type|text|Y|SEND或REFER
attempt_no|integer|Y|同请求输入项内实际发送顺序，包含拆分报文及允许的重试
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
attempt_state|text|Y|PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、PARTIAL、REJECTED、FAILED、UNKNOWN
error_code|text|N|本次尝试错误码
error_message|text|N|本次尝试错误说明
raw_outbound|text|N|实际原始FIX应用报文，仅审计；不含登录报文或凭据
created_at|timestamptz|Y|发送意图持久化时间，必须在外部发送前
sent_at|timestamptz|N|实际发出时间；未知窗口不可补造
ack_at|timestamptz|N|最近有效回执时间
updated_at|timestamptz|Y|最近处理时间
''', ('attempt_key',), [('attempt_key','message_id'), ('attempt_key','message_id','request_key','input_no','operation_type'), ('attempt_key','environment','venue','session_name'), ('environment','venue','session_name','venue_business_date','venue_message_id','venue_operation_no')], ["operation_type IN ('SEND','REFER')", 'input_no > 0 AND attempt_no > 0 AND venue_operation_no > 0', "attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN')"])
fk('quote_send_records', ('message_id','environment','owner_user_id'), 'quote_send_messages', ('message_id','environment','owner_user_id'))
fk('quote_send_records', ('request_key','environment','owner_user_id'), 'quote_send_requests', ('request_key','environment','owner_user_id'))
index('uq_send_record_no', 'quote_send_records', 'request_key, input_no, attempt_no')

table('quote_send_targets', '一次实际撤价报文覆盖的逐笔目标；支持一组拆开发送及部分回执', 'QtIntake', '''
attempt_key|bigint|Y|实际发送记录
refer_key|bigint|Y|对应的一笔撤价记录
quota_id|text|Y|该报文覆盖的外发报价
message_id|text|Y|复合外键保证同一原消息
request_key|bigint|Y|复合外键保证同一撤价请求
input_no|integer|Y|复合外键保证同一输入项
operation_type|text|Y|固定REFER；不能绑定到新增发送
venue_client_quote_id|text|N|已取得的QT 18031；TEXT没有时为空，不伪造
''', ('attempt_key','quota_id'), checks=["operation_type='REFER'"])
fk('quote_send_targets', ('attempt_key','message_id','request_key','input_no','operation_type'), 'quote_send_records', ('attempt_key','message_id','request_key','input_no','operation_type'))
fk('quote_send_targets', ('refer_key','quota_id','message_id','request_key','input_no'), 'quote_send_refers', ('refer_key','quota_id','message_id','request_key','input_no'))

table('quote_send_receipts', '每次收到的原始业务回执；重复/冲突/未关联回执都留事实', 'QtIntake', '''
receipt_key|bigint|Y|一次收到的ACK编号，多行共享；重复收到另分配编号保留事实
detail_no|integer|Y|循环组原顺序，从1开始；无明细时为1
detail_count|integer|Y|原ACK明细数量；没有明细为0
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
raw_inbound|text|N|完整原始业务回执只在detail_no=1保存；其他行同receipt_key读取，避免重复大正文
routing_type|integer|N|QT 216原值
routing_id|text|N|QT 217原值
venue_client_quote_id|text|N|QT 18031原值
venue_quote_id|text|N|回执若带Venue报价ID则保留原值
error_type|integer|N|QT 18218原值，区分报价处理与聊天发送失败
error_message|text|N|QT 58原说明；没有逐笔字段时为空
received_at|timestamptz|Y|实际接收时间
applied_at|timestamptz|N|合并到业务状态的时间
''', ('receipt_key','detail_no'), [('receipt_key','detail_no','attempt_key')], checks=["detail_no > 0 AND detail_count >= 0 AND ((detail_count=0 AND detail_no=1) OR (detail_count>0 AND detail_no<=detail_count))", "(detail_no=1) = (raw_inbound IS NOT NULL)", "(match_state='MATCHED') = (attempt_key IS NOT NULL)", "match_state IN ('MATCHED','UNMATCHED','AMBIGUOUS')", "apply_state IN ('PENDING','APPLIED','DUPLICATE','CONFLICT')"])
fk('quote_send_receipts', ('attempt_key','environment','venue','session_name'), 'quote_send_records', ('attempt_key','environment','venue','session_name'))
fk('quote_send_events', ('source_attempt_key','message_id'), 'quote_send_records', ('attempt_key','message_id'))
fk('quote_send_events', ('source_receipt_key','source_receipt_detail_no','source_attempt_key'), 'quote_send_receipts', ('receipt_key','detail_no','attempt_key'))

table('quote_send_policies', '用户策略身份及当前版本指针；不用stream，不参与已发送消息重新匹配', 'QuoteSvr', '''
policy_id|text|Y|对外策略ID
environment|text|Y|策略所属环境
owner_user_id|text|Y|策略所属用户
current_version|bigint|Y|当前已提交配置版本
revision|bigint|Y|并发修改版本；删除也递增
created_at|timestamptz|Y|首次创建时间
updated_at|timestamptz|Y|最近保存/删除时间
deleted_at|timestamptz|N|逻辑删除时间；不物理删除历史
''', ('policy_id',), [('policy_id','environment','owner_user_id')], checks=['current_version > 0 AND revision > 0'])

table('quote_send_policy_versions', '不可变策略配置快照；回滚复制旧配置生成新版本', 'QuoteSvr', '''
policy_id|text|Y|策略身份外键
version|bigint|Y|该策略内递增版本
name|text|Y|当时策略名称
enabled|boolean|Y|当时是否启用
effective_time|timestamptz|N|前端选择策略时使用的生效时间
restored_from_version|bigint|N|回滚来源历史版本，普通保存为空
created_by|text|Y|本次配置维护者
created_at|timestamptz|Y|版本建立时间
''', ('policy_id','version'), checks=['version > 0', 'restored_from_version IS NULL OR restored_from_version < version'])
fk('quote_send_policy_versions', ('policy_id',), 'quote_send_policies', ('policy_id',))
fk('quote_send_policy_versions', ('policy_id','restored_from_version'), 'quote_send_policy_versions', ('policy_id','version'))
fk('quote_send_policies', ('policy_id','current_version'), 'quote_send_policy_versions', ('policy_id','version'), True)

table('quote_send_policy_scopes', '适用范围的多值条件；有明确列，不用scope JSON或任意键值袋', 'QuoteSvr', '''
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
fk('quote_send_policy_scopes', ('policy_id','version'), 'quote_send_policy_versions', ('policy_id','version'))

table('quote_send_policy_template_parts', 'templateParts按顺序展开，字段片段与固定文字分列', 'QuoteSvr', '''
policy_id|text|Y|所属策略
version|bigint|Y|所属不可变版本
part_no|integer|Y|模板片段顺序，从1开始
part_type|text|Y|FIELD或TEXT
field_name|text|N|FIELD时的协议字段名，由前端解释
text_value|text|N|TEXT时的固定文字，按原值保存
''', ('policy_id','version','part_no'), checks=['part_no > 0', "(part_type='FIELD' AND field_name IS NOT NULL AND text_value IS NULL) OR (part_type='TEXT' AND field_name IS NULL AND text_value IS NOT NULL)"])
fk('quote_send_policy_template_parts', ('policy_id','version'), 'quote_send_policy_versions', ('policy_id','version'))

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

index('ix_msg_owner_time', 'quote_send_messages', 'environment, owner_user_id, (COALESCE(sent_at,created_at)) DESC, message_id DESC')
index('ix_msg_owner_state', 'quote_send_messages', 'environment, owner_user_id, send_state, (COALESCE(sent_at,created_at)) DESC, message_id DESC')
index('ix_quota_security', 'quote_send_details', 'security_id, message_id, quota_id')
index('ix_msg_source_quotes', 'quote_send_messages', 'source_quote_ids', method='gin')
index('ix_refer_message', 'quote_send_refers', 'message_id, created_at DESC')
index('ix_refer_quote', 'quote_send_refers', 'quota_id, created_at DESC')
index('ix_parse_recovery', 'quote_send_messages', 'parse_next_attempt_at, message_id', "parse_status IN ('PENDING','FAILED')")
index('ix_send_recovery', 'quote_send_records', 'attempt_state, updated_at, attempt_key', "attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN')")
index('ix_receipt_match', 'quote_send_receipts', 'environment, venue, session_name, venue_business_date, venue_message_id, venue_operation_no')
index('ix_receipt_recovery', 'quote_send_receipts', 'received_at, receipt_key', "apply_state='PENDING'")
index('ix_event_recovery', 'quote_send_events', 'environment, owner_user_id, user_sequence', "output_state='PENDING'")
index('ix_policy_owner', 'quote_send_policies', 'environment, owner_user_id, updated_at DESC', 'deleted_at IS NULL')
index('ix_crm_reverse', 'crm_venue_links', 'crm_org_id, crm_contact_id, environment, venue')


def validate():
    assert len(TABLES) == 13
    assert 'outbound_message_sources' not in TABLES
    assert ('source_quote_ids', 'text[]') in [(c[0], c[1]) for c in TABLES['quote_send_messages']['columns']]
    for name,t in TABLES.items():
        names={c[0] for c in t['columns']}
        assert set(t['pk']) <= names
        assert all(set(u)<=names for u in t['unique'])
        assert all(c[1] not in ('json','jsonb') or (name == 'quote_send_requests' and c[0] == 'response') for c in t['columns'])
        assert all(c[2] for c in t['columns'] if c[0] in t['pk'])
    for child,cols,parent,refcols,_ in FKS:
        c={row[0]:row[1] for row in TABLES[child]['columns']}
        p={row[0]:row[1] for row in TABLES[parent]['columns']}
        assert len(cols)==len(refcols)
        assert tuple(refcols) in [TABLES[parent]['pk'], *TABLES[parent]['unique']]
        assert all(c[x]==p[y] for x,y in zip(cols,refcols)), (child,parent)
    # 对照已定明细协议，除派生字段外必须有物理列，不能藏进通用payload。
    quota_fields = {'quotaId':'quota_id','securityId':'security_id','side':'side','quoteType':'quote_type','yieldType':'yield_type','price':'price','quantity':'quantity','quantityUnit':'quantity_unit','tradeDate':'trade_date','settlType':'settl_type','settlementDate':'settlement_date','referState':'refer_state'}
    assert set(quota_fields.values()) <= {c[0] for c in TABLES['quote_send_details']['columns']}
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

**本次按已讨论口径合并：请求与首次应答一张表，撤价一张表，QT回执一张表；来源ID直接放消息表。** 发送业务统一使用quote_send_前缀，与现有quotes表明确区分；包括待发送、已发送及失败状态，不是仅存已发成功记录。crm_venue_links属于共享账号关联，保留原名。共13张：发送相关8张，策略配置4张，CRM账号关联1张；策略尚未逐项讨论，本次不改其版本管理语义。

业务字段保持独立列。只有quote_requests.response作为第一次完整应答的JSONB快照，用于幂等重试，后续ACK不覆盖；它不替代业务表，也不用于报价筛选。source_quote_ids使用原生TEXT[]，正文及原始FIX使用TEXT。

| 范围 | 表及职责 |
|---|---|
| 接口受理 | quote_send_requests：请求去重、首次应答，合并原request/results |
| 报价消息与要素 | quote_send_messages：正文、收件人、来源ID、发送/解析状态；quote_send_details：逐笔券价量及清算 |
| 撤价 | quote_send_refers：一个撤价目标一行，包含请求归属、范围、期限和结果，不设请求头表 |
| 实际发送 | quote_send_records：每次实际发送；quote_send_targets：该次撤价报文实际覆盖哪些目标 |
| 渠道回执 | quote_send_receipts：每条ACK明细一行，没有明细也保留一行，不设回执头表 |
| 状态留痕 | quote_send_events：已提交状态变化与补消息依据 |
| 报价策略 | quote_send_policies、quote_send_policy_versions、quote_send_policy_scopes、quote_send_policy_template_parts |
| 账号关联 | crm_venue_links：CRM与Venue账号关联；账号互转复用现有QT目录 |

所有表使用部署db.schema，不写死schema。首期同一FICC数据库，QuoteSvr与QtIntake各自写所属表，跨进程仍使用异步命令/事件，不把数据库当实时消息总线。以后拆库需替换跨服务物理FK。请求记录按已有公共幂等机制实现；本文给出统一字段目标，不是在旧requests之外同时维护第二套去重账。实施时须核对旧机制按topic隔离与本方案跨send/sendQuote统一范围的差异，另评审迁移。

### ER：报价消息与撤价

![业务台账ER图](assets/qt-unified-send/er-business.svg)

现有quotes及历史记录保存站内报价，保持原表名和业务不变；quote_send_messages记录对外发送的正文和收件人，quote_send_details记录外发逐笔要素。messageId是正文×收件人，quotaId是消息内一笔外发报价；source_quote_ids关联来源站内quoteId，手工输入没有来源时为空数组。外发记录不等于在站内创建一笔新报价。实线为数据库FK，虚线为逻辑引用。图展示主要关系，完整复合约束见下方字段与SQL。

### ER：发送与QT回执

![实际发送及回执ER图](assets/qt-unified-send/er-venue.svg)

一个实际发送记录可以覆盖多笔撤价，关联表只表达这次实际发出了哪些目标，不另建撤价请求头。回执重复或未知也保留，不能用后来结果覆盖原始事实。

### ER：策略与CRM

![策略及CRM关联ER图](assets/qt-unified-send/er-policy.svg)

策略版本不可变，回滚生成新版本、删除保留历史。模板片段按顺序保存；scope同维度取并集，不同维度取交集。尚未定义的sendDefaults不预造字段。

### 逐表字段

“必填”对应NOT NULL。业务ID用TEXT，内部关联键用BIGINT，价格/报量用NUMERIC，日期用DATE，时间用TIMESTAMPTZ。没有值不以0或当前时间伪造。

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
    chunks += ['''### 合并后的处理约束

1. **请求结果只保存一次。** 后台事务保存请求、消息、明细和首次response，提交后异步返回ACCEPTED。处理尚未完成的重复请求合并等待；完成后复用第一次应答，后来发送成功或失败只更新业务状态。整批校验失败也能在请求内保存完整应答，不再为结果建表。进程恢复分批核查，不能无限全量缓存历史请求。
2. **撤价目标一次固定。** quote_refers每行对应一笔目标，同request_key/input_no表示一次用户选择，公共期限与选择范围少量重复。首次受理在一个事务写全目标和请求response，此后不随分页/行情变化增减。完全不合法或无目标时只保存请求错误，不伪造quotaId。复合FK保证同用户、环境、消息和报价；同输入项公共值一致、固定集合及输入位置由应用一次构建并原子提交。
3. **重叠和重试。** 同一quotaId最多一条在途/UNKNOWN实际撤价记录；重复目标通过reused_refer_key指向原实际执行记录，不形成复用链。后续实际发送通过quote_send_targets指回目标。明确未发送且允许重试时才能新建发送记录；未知不自动重发。部分ACK只更新对应目标，不将全组一律标成功或失败。
4. **回执一表。** 同次收到的ACK共用receipt_key；逐明细detail_no从1开始，无循环组时detail_count=0并保存detail_no=1。公共协议字段允许重复，完整FIX只存第1行。一次ACK的所有行由QtIntake原子保存且公共值一致，原始事实不覆盖；match/apply状态可以后续更新。再次收到相同ACK另记receipt_key并标重复，状态应用保持幂等。收件地址不等于quotaId，未取得可靠映射时不猜测逐笔成功。
5. **状态与历史。** 消息/明细存当前状态；quote_message_events存已提交变化。QuoteSvr合并QtIntake事件，在同一后台事务更新状态及留痕，提交完成用内存变化驱动VMS，不读回数据库再推送。每用户流水不引入全局锁。事件通过发送记录及具体回执行追溯依据；补拉不连续时重建View，不把最新快照当旧版本。
6. **外部来源与保留。** source_quote_ids是逻辑引用，可跨当日/历史，数组元素不建普通FK；CRM及QT目录同样不绑定历史删除生命周期。未知/未完成消息不按日清掉。其余FK采用NO ACTION，保留期限确定后按实际依赖逆序后台归档。不得删除仍被复用的撤价或回执事实。纯文本REF被QT接受仍不代表原生报价撤销成功。

### 主要索引

| 用途 | 索引/约束 |
|---|---|
| 请求去重 | quote_send_requests(environment,owner_user_id,request_id)唯一；内容摘要包含入口，发送入口共用幂等范围 |
| 本人消息列表 | quote_messages的用户/显示时间/ID索引，常用状态另设前缀 |
| 分组与券码 | quote_send_details(message_id,quote_no)唯一；security_id索引只保证精确查找，包含匹配另验执行计划 |
| 来源反查 | source_quote_ids的GIN索引，使用数组包含条件@> |
| 撤价与发送 | request/input/目标唯一；每quota在途部分唯一；实际发送request/input/attempt_no唯一 |
| QT关联 | 环境、Venue、会话、日期、18044、18217定位实际发送；回执不按该键唯一，保留重复事实 |
| 启动与故障恢复 | 待解析、待发送、待应用回执、待输出事件的部分索引；有界分批加载 |
| 配置 | 策略所属用户索引，CRM账号当前确认关联唯一及反查索引 |

[SQL评审稿：逐列中文说明、主外键及索引](assets/qt-unified-send/schema-review.sql)。没有连接数据库或执行DDL；请求应答JSONB是明确的技术快照例外。发送期限默认值、历史保留期、迁移及真实并发恢复测试仍待实施评审。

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
    d=base.Diagram(1880,1010,'ER 1 · 报价消息与撤价','请求内保存首次应答；来源ID放消息数组；撤价每个目标一行。实线FK，虚线逻辑引用。')
    def box(x,y,title,lines): d.box(x,y,540,155,title,lines,title_size=19)
    box(30,130,'quote_send_requests · 请求记录',['PK request_key','用户＋request_id唯一','请求状态 / 首次response，不再设结果表'])
    box(660,130,'quote_send_messages · 报价消息',['PK message_id / FK request_key','正文、收件人、source_quote_ids','发送状态 / 解析状态 / revision'])
    box(1290,130,'quote_send_details · 报价明细',['PK quota_id / FK message_id','券、方向、价、量、清算','逐笔Refer当前状态'])
    box(660,500,'quote_send_refers · 撤价记录',['PK refer_key / FK request、message、quota','每个目标一行，共用request_key/input_no','选择范围、期限、逐笔结果、复用关联'])
    box(1290,500,'quote_send_events · 状态留痕',['PK event_key / FK message、quota','每用户流水 / 父版本 / 状态变化','可追溯实际发送及对应回执行'])
    d.box(30,500,540,155,'站内报价 / 历史报价（已有）',['source_quote_ids逻辑关联','不单建来源表','不依赖日切后原对象仍在当前表'],color='#758398',dashed=True,title_size=19)
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(300,285),(300,390),(780,390),(780,500)],'请求1 → N撤价目标',(340,358))
    d.arrow([(930,285),(930,500)],'消息1 → N',(948,420))
    d.arrow([(1560,285),(1560,365),(1110,365),(1110,500)],'报价1 → N撤价记录',(1220,330))
    d.arrow([(1200,250),(1245,250),(1245,570),(1290,570)],'消息1 → N事件',(1280,440))
    d.arrow([(700,285),(620,285),(620,460),(300,460),(300,500)],'source_quote_ids',(352,430),dashed=True,color='#758398')
    d.text(32,780,'批量目标同事务固定；请求去重、撤价结果和QT实际发送不是同一种状态。',20)
    d.text(32,825,'消息及报价明细不重复正文；撤价共用字段允许少量重复，不再为此建请求头。',20)
    d.save('er-business')
    d=base.Diagram(1880,1010,'ER 2 · 发送记录与渠道回执','QtIntake写发送和ACK，QuoteSvr写业务状态；后台异步提交并传事件，不占实时处理线程。')
    box(30,130,'quote_send_messages / quote_send_requests',['消息与请求（已有业务父对象）','message_id / request_key','请求输入位置input_no固定'])
    box(660,130,'quote_send_records · 实际发送',['PK attempt_key / FK message、request','operation_type：SEND / REFER','实际正文、地址、18044、18217、状态'])
    box(1290,130,'quote_send_receipts · 渠道回执',['PK receipt_key＋detail_no','FK attempt_key可空，未知也保存','ACK公共值＋逐笔结果；原文只存首行'])
    box(30,540,'quote_send_refers · 撤价记录',['每个目标一行，固定quotaId','一笔可有明确允许的后续发送','未知结果不自动重发'])
    box(660,540,'quote_send_targets · 实际覆盖目标',['PK attempt_key＋quota_id','复合FK绑定同请求、输入、消息、目标','18031映射；支持拆分发送和部分回执'])
    box(1290,540,'quote_send_events · 变化依据',['FK source_attempt_key','FK source_receipt_key＋detail_no','按真实结果合并，不用接收时间猜测'])
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(930,285),(930,540)],'1 → N（REFER）',(950,391))
    d.arrow([(570,615),(660,615)],'1 → N',(582,578))
    d.arrow([(1560,285),(1560,540)],'回执行1 → N事件',(1580,391))
    d.text(32,825,'没有循环组的ACK也存一行；一条ACK所有行原子保存，完整原文只存一次。',20)
    d.text(32,870,'首次应答不被ACK覆盖；发送成功不等于成交，也不等于原生撤价成功。',20)
    d.save('er-venue')
    d=base.Diagram(1880,1000,'ER 3 · 策略配置与CRM关联','策略参数展开为不可变版本及明细；发消息不依赖策略的当前版本，不把配置与运行状态混在一起。')
    box(30,130,'quote_send_policies · 策略',['PK policy_id','owner / current_version / revision','逻辑删除，不删历史'])
    box(660,130,'quote_send_policy_versions · 版本',['PK policy_id＋version / FK policy_id','name、enabled、effective_time','回滚生成新版本；保留来源版本'])
    box(1290,130,'quote_send_policy_template_parts',['PK policy_id＋version＋part_no','FK策略版本','FIELD字段名 / TEXT固定文字'])
    box(660,505,'quote_send_policy_scopes · 范围',['PK policy_id＋version＋condition_no','FK策略版本；一行一个明确维度值','券、债类、人员、机构、市场、方向分列'])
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
