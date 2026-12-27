-- QT上行关系模型评审稿：不是运行迁移，不接入启动/Jenkins。
-- ficc_schema必须来自部署db.schema；没有默认业务schema，不创建schema。
-- 下述为psql标识符变量语法；仅评审，末尾ROLLBACK。不包含凭据、测试铺底或既有表变更。
BEGIN;

CREATE TABLE :"ficc_schema".outbound_requests (
    request_key bigint NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    request_id text NOT NULL,
    topic text NOT NULL,
    fingerprint_version smallint NOT NULL,
    request_fingerprint bytea NOT NULL,
    request_state text NOT NULL,
    input_count integer NOT NULL,
    created_at timestamptz NOT NULL,
    completed_at timestamptz,
    PRIMARY KEY (request_key),
    UNIQUE (environment, owner_user_id, request_id),
    UNIQUE (request_key, environment, owner_user_id),
    CHECK (input_count > 0),
    CHECK (request_state IN ('PROCESSING','COMPLETED','FAILED'))
);
COMMENT ON TABLE :"ficc_schema".outbound_requests IS '一次客户端请求及幂等凭据；发送、Refer、策略写操作共用，不替代messageId；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.request_key IS '内部雪花主键，不新增前端ID';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.environment IS '部署环境；不由请求任意指定';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.owner_user_id IS '登录STC用户ID；与环境、request_id共同界定重试';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.request_id IS '客户端requestId原值';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.topic IS '原请求主题，换入口不能沿用同请求号改变内容';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.fingerprint_version IS '规范化规则版本；保证升级后仍能核查原请求';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.request_fingerprint IS '完整输入的规范化摘要，仅用于内容一致性，不用于生成ID';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.request_state IS 'PROCESSING、COMPLETED、FAILED；不是QT发送结果';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.input_count IS '原输入项数，保留批量顺序及完整应答判定';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.created_at IS '首次收到请求时间';
COMMENT ON COLUMN :"ficc_schema".outbound_requests.completed_at IS '首次受理结果已持久保存的时间';

CREATE TABLE :"ficc_schema".outbound_messages (
    message_id text NOT NULL,
    request_key bigint NOT NULL,
    input_no integer NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    owner_user_name text NOT NULL,
    venue text NOT NULL,
    sender_address_type text NOT NULL,
    sender_address text NOT NULL,
    recipient_address_type text NOT NULL,
    recipient_address text NOT NULL,
    recipient_institution_name text,
    recipient_contact_name text,
    recipient_credit_code text,
    recipient_crm_org_id text,
    recipient_crm_contact_id text,
    text_body text NOT NULL,
    requested_valid_until timestamptz,
    valid_until_time timestamptz NOT NULL,
    send_state text NOT NULL,
    send_error_code text,
    send_error_message text,
    venue_error_code text,
    elements_source text NOT NULL,
    parse_status text NOT NULL,
    parse_error_code text,
    parse_error_message text,
    parse_business_date date NOT NULL,
    parse_timezone text NOT NULL,
    parse_attempt_count integer NOT NULL,
    parse_next_attempt_at timestamptz,
    revision bigint NOT NULL,
    created_at timestamptz NOT NULL,
    sent_at timestamptz,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (message_id),
    UNIQUE (request_key, input_no),
    UNIQUE (message_id, environment, owner_user_id),
    CHECK (input_no > 0),
    CHECK (revision > 0),
    CHECK (parse_attempt_count >= 0),
    CHECK (elements_source IN ('PARSER','CLIENT')),
    CHECK (parse_status IN ('PENDING','READY','EMPTY','FAILED','NOT_REQUIRED')),
    CHECK (send_state IN ('ACCEPTED','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN'))
);
COMMENT ON TABLE :"ficc_schema".outbound_messages IS '一段确认正文×一个收件人的父消息；发送和解析当前状态；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.message_id IS '对外messageId，持久保存且不可变';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.request_key IS '原发送请求外键；Refer请求另存，不覆盖它';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.input_no IS '原messages数组位置，从1开始';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.environment IS '与原请求相同；复合外键防跨环境引用';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.owner_user_id IS '消息所属STC用户；复合外键防串用户';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.owner_user_name IS '发送时STC用户名快照，便于历史展示';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.venue IS 'QT；后续Venue沿用此列，不复用QT专有编号';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.sender_address_type IS '实际本方地址类型';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.sender_address IS '受理时确定的本方Venue账号，重启不重新选发件人';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_address_type IS '提交的QT_NICK_ID或QT_NUMBER';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_address IS '用户确认的收件地址；不得被刷新目录覆盖';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_institution_name IS '发送时对手机构名快照；没有CRM也可发送';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_contact_name IS '发送时对手姓名快照';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_credit_code IS '当时已知机构统一社会信用代码';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_crm_org_id IS '当时CRM机构关联，仅逻辑引用，可空';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.recipient_crm_contact_id IS '当时CRM人员关联，仅逻辑引用，可空';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.text_body IS '用户确认的完整文本；不是JSON容器';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.requested_valid_until IS '请求中是否显式给validUntilTime及其原值';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.valid_until_time IS '按已确定规则生效的发送期限；默认值待业务定稿，不在DDL猜值';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.send_state IS 'ACCEPTED、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、REJECTED、FAILED、UNKNOWN';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.send_error_code IS '当前发送错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.send_error_message IS '当前发送错误说明';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.venue_error_code IS '原QT或其他Venue错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.elements_source IS 'PARSER或CLIENT；不是报价来源机构';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_status IS 'PENDING、READY、EMPTY、FAILED、NOT_REQUIRED';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_error_code IS '解析错误码，与发送错误分离';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_error_message IS '解析错误说明';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_business_date IS '首次解析采用的业务日期，跨日恢复不得换成重试日';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_timezone IS '解析日期上下文时区；首期Asia/Shanghai';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_attempt_count IS '已尝试解析次数，初值0';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.parse_next_attempt_at IS '后台恢复或重试时点；不作为日常轮询总线';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.revision IS '父消息版本，发送、解析、Refer变化统一递增';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.created_at IS '提交时间，对应createTime';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.sent_at IS '首次明确实际发出时间，对应sentTime';
COMMENT ON COLUMN :"ficc_schema".outbound_messages.updated_at IS '最近状态/要素变更时间';

CREATE TABLE :"ficc_schema".outbound_quotas (
    quota_id text NOT NULL,
    message_id text NOT NULL,
    quote_no integer NOT NULL,
    security_id text,
    side text,
    quote_type text,
    yield_type text,
    price numeric,
    quantity numeric,
    quantity_unit text,
    currency text,
    trade_date date,
    settl_type text,
    settlement_date date,
    refer_state text NOT NULL,
    refer_error_code text,
    refer_error_message text,
    refer_venue_error_code text,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (quota_id),
    UNIQUE (message_id, quote_no),
    UNIQUE (quota_id, message_id),
    CHECK (quote_no > 0),
    CHECK (side IS NULL OR side IN ('1','2')),
    CHECK (quantity IS NULL OR quantity >= 0),
    CHECK (refer_state IN ('NONE','PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN'))
);
COMMENT ON TABLE :"ficc_schema".outbound_quotas IS '一笔外发报价明细；对应quotes数组元素，独立于站内quotes表；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.quota_id IS '对外quotaId，按用户指定拼写，不叫itemId';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.message_id IS '父消息外键，不重复存正文或收件人';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.quote_no IS '首次采用的组内顺序，从1开始；不作为报价ID';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.security_id IS '券码，含市场后缀；未识别保留空';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.side IS '1 Bid、2 Ofr；未知为空';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.quote_type IS '沿用现有价格类型，不混用QT的价格类型枚举';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.yield_type IS '沿用现有到期/行权收益率口径';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.price IS '报价数值；保留十进制精度，缺失为空，不用0或浮点数代替';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.quantity IS '报量原数值；保留精度，与quantity_unit共同解释';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.quantity_unit IS 'WAN等原协议单位；不无声换算';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.currency IS '已知币种，未给不猜补';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.trade_date IS '该笔交易日期';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.settl_type IS '清算速度原协议值';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.settlement_date IS '明确清算日期，可与特殊清算速度并存';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.refer_state IS '该笔撤价通知当前状态，初始NONE；不覆盖原发送结果';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.refer_error_code IS '本笔Refer错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.refer_error_message IS '本笔Refer错误说明';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.refer_venue_error_code IS '本笔Venue原始错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.created_at IS '明细首次建立时间';
COMMENT ON COLUMN :"ficc_schema".outbound_quotas.updated_at IS '该明细最近状态更新时间';

CREATE TABLE :"ficc_schema".outbound_message_sources (
    message_id text NOT NULL,
    source_no integer NOT NULL,
    source_quote_id text NOT NULL,
    PRIMARY KEY (message_id, source_no),
    CHECK (source_no > 0)
);
COMMENT ON TABLE :"ficc_schema".outbound_message_sources IS 'relatedQuoteIds逐项保存，保持原顺序；关联来价但不据此撤销站内报价；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_message_sources.message_id IS '父消息外键';
COMMENT ON COLUMN :"ficc_schema".outbound_message_sources.source_no IS '原relatedQuoteIds数组位置，从1开始';
COMMENT ON COLUMN :"ficc_schema".outbound_message_sources.source_quote_id IS '来源报价ID原值；跨当日/历史对象的逻辑引用';

CREATE TABLE :"ficc_schema".outbound_refer_commands (
    refer_key bigint NOT NULL,
    request_key bigint NOT NULL,
    message_id text NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    target_no integer NOT NULL,
    selection_scope text NOT NULL,
    valid_until_time timestamptz NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (refer_key),
    UNIQUE (request_key, target_no),
    UNIQUE (refer_key, message_id),
    CHECK (target_no > 0),
    CHECK (selection_scope IN ('ALL','SELECTED'))
);
COMMENT ON TABLE :"ficc_schema".outbound_refer_commands IS '一次Refer请求内一个父消息的撤价范围与执行参数；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.refer_key IS '内部雪花主键，不新增对外deliveryId或groupId';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.request_key IS '本次Refer请求，不是原发送请求';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.message_id IS '原发送父消息';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.environment IS '复合外键约束同环境';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.owner_user_id IS '复合外键约束同用户';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.target_no IS '原targets数组位置，按此恢复响应顺序';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.selection_scope IS 'ALL或SELECTED；对应quotaIds省略或显式提供';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.valid_until_time IS '本次Refer任务期限，不能套用旧消息发送期限；数值规则待定';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_commands.created_at IS '撤价意图持久受理时间';

CREATE TABLE :"ficc_schema".outbound_refer_targets (
    refer_key bigint NOT NULL,
    quota_id text NOT NULL,
    message_id text NOT NULL,
    target_no integer NOT NULL,
    reused_refer_key bigint,
    execution_state text NOT NULL,
    error_code text,
    error_message text,
    venue_error_code text,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (refer_key, quota_id),
    UNIQUE (refer_key, target_no),
    UNIQUE (refer_key, quota_id, message_id),
    CHECK (target_no > 0),
    CHECK (reused_refer_key IS NULL OR reused_refer_key <> refer_key),
    CHECK ((execution_state = 'REUSED') = (reused_refer_key IS NOT NULL)),
    CHECK (execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN','REUSED'))
);
COMMENT ON TABLE :"ficc_schema".outbound_refer_targets IS '首次受理后固定的逐笔撤价集合，支持部分成功与重叠请求复用；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.refer_key IS '所属撤价命令外键';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.quota_id IS '目标外发报价，不是站内quoteId';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.message_id IS '用于复合外键，禁止将其他组的quotaId塞入本组';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.target_no IS '本组目标顺序，首次固定';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.reused_refer_key IS '复用的原执行命令；同quotaId的任务已在途/未知/成功时不另发';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.execution_state IS 'PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、REJECTED、FAILED、UNKNOWN、REUSED';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.error_code IS '本次目标执行错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.error_message IS '本次目标执行错误说明';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.venue_error_code IS '原Venue错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.created_at IS '目标集合固定时间';
COMMENT ON COLUMN :"ficc_schema".outbound_refer_targets.updated_at IS '该执行结果更新时间';

CREATE TABLE :"ficc_schema".outbound_request_results (
    request_key bigint NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    result_no integer NOT NULL,
    input_no integer NOT NULL,
    message_id text,
    quota_id text,
    result_code text NOT NULL,
    result_message text NOT NULL,
    accepted_state text,
    accepted_revision bigint,
    error_field text,
    error_value text,
    result_policy_id text,
    result_policy_version bigint,
    result_policy_revision bigint,
    result_updated_at timestamptz,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (request_key, result_no),
    CHECK (result_no > 0 AND input_no > 0),
    CHECK (quota_id IS NULL OR message_id IS NOT NULL),
    CHECK (result_policy_version IS NULL OR result_policy_id IS NOT NULL)
);
COMMENT ON TABLE :"ficc_schema".outbound_request_results IS '冻结首次返回的逐项受理结果；重试不能用后来状态冒充首次结果；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.request_key IS '客户端请求外键';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.environment IS '与请求及所引用消息相同';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.owner_user_id IS '与请求及所引用消息相同';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_no IS '首次响应行顺序，从1开始';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.input_no IS '原messages/targets输入项位置';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.message_id IS '已识别或已建立的消息；格式错误时可空';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.quota_id IS 'Refer逐笔结果目标；发送受理结果为空';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_code IS '首次逐项业务码';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_message IS '首次逐项说明';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.accepted_state IS '首次受理返回的发送状态或Refer状态';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.accepted_revision IS '首次发送受理返回的父revision';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.error_field IS '拒绝的字段名';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.error_value IS '被拒绝的业务字段值，不保存凭据';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_policy_id IS '策略写请求首次返回的policyId';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_policy_version IS '策略写请求返回版本';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_policy_revision IS '策略写请求返回并发版本';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.result_updated_at IS '策略写请求首次返回时间';
COMMENT ON COLUMN :"ficc_schema".outbound_request_results.created_at IS '首次响应落库时间';

CREATE TABLE :"ficc_schema".outbound_events (
    event_key bigint NOT NULL,
    message_id text NOT NULL,
    quota_id text,
    source_attempt_key bigint,
    source_receipt_key bigint,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    user_sequence bigint NOT NULL,
    message_revision bigint NOT NULL,
    change_no integer NOT NULL,
    event_type text NOT NULL,
    previous_state text,
    new_state text,
    error_code text,
    error_message text,
    venue_error_code text,
    occurred_at timestamptz NOT NULL,
    output_state text NOT NULL,
    published_at timestamptz,
    PRIMARY KEY (event_key),
    UNIQUE (environment, owner_user_id, user_sequence),
    UNIQUE (message_id, message_revision, change_no),
    CHECK (user_sequence > 0 AND message_revision > 0 AND change_no > 0),
    CHECK (source_receipt_key IS NULL OR source_attempt_key IS NOT NULL),
    CHECK (event_type IN ('SEND_STATE','PARSE_STATE','QUOTA_CREATED','REFER_STATE')),
    CHECK (output_state IN ('PENDING','PUBLISHED'))
);
COMMENT ON TABLE :"ficc_schema".outbound_events IS '状态变化事实及后台输出恢复依据；不存整个消息JSON快照；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_events.event_key IS '内部雪花主键，非全局业务排序锁';
COMMENT ON COLUMN :"ficc_schema".outbound_events.message_id IS '父消息';
COMMENT ON COLUMN :"ficc_schema".outbound_events.quota_id IS 'Refer明细变化时填写；父状态变化为空';
COMMENT ON COLUMN :"ficc_schema".outbound_events.source_attempt_key IS '引起本次变化的实际发送；初始受理/解析变化为空';
COMMENT ON COLUMN :"ficc_schema".outbound_events.source_receipt_key IS '引起本次变化的已关联回执；超时等本地变化为空';
COMMENT ON COLUMN :"ficc_schema".outbound_events.environment IS '与消息相同，支持按用户补消息';
COMMENT ON COLUMN :"ficc_schema".outbound_events.owner_user_id IS '事件归属用户';
COMMENT ON COLUMN :"ficc_schema".outbound_events.user_sequence IS '同用户/环境的有序流水，后台批量分配，不跨用户竞争';
COMMENT ON COLUMN :"ficc_schema".outbound_events.message_revision IS '该事件提交后的父版本';
COMMENT ON COLUMN :"ficc_schema".outbound_events.change_no IS '同一父版本内变更顺序，从1开始';
COMMENT ON COLUMN :"ficc_schema".outbound_events.event_type IS 'SEND_STATE、PARSE_STATE、QUOTA_CREATED、REFER_STATE';
COMMENT ON COLUMN :"ficc_schema".outbound_events.previous_state IS '该状态域原值';
COMMENT ON COLUMN :"ficc_schema".outbound_events.new_state IS '该状态域新值';
COMMENT ON COLUMN :"ficc_schema".outbound_events.error_code IS '该次变化的错误码';
COMMENT ON COLUMN :"ficc_schema".outbound_events.error_message IS '该次变化的说明';
COMMENT ON COLUMN :"ficc_schema".outbound_events.venue_error_code IS '该次原Venue错误';
COMMENT ON COLUMN :"ficc_schema".outbound_events.occurred_at IS '业务变化时间';
COMMENT ON COLUMN :"ficc_schema".outbound_events.output_state IS 'PENDING或PUBLISHED；指内部可靠输出，不是客户已读';
COMMENT ON COLUMN :"ficc_schema".outbound_events.published_at IS '输出完成时间';

CREATE TABLE :"ficc_schema".venue_send_attempts (
    attempt_key bigint NOT NULL,
    message_id text NOT NULL,
    refer_key bigint,
    operation_type text NOT NULL,
    attempt_no integer NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    venue text NOT NULL,
    session_name text NOT NULL,
    venue_business_date date NOT NULL,
    venue_message_id text NOT NULL,
    venue_operation_no integer NOT NULL,
    protocol_message_type text NOT NULL,
    trans_type text NOT NULL,
    sender_address text NOT NULL,
    recipient_address_type text NOT NULL,
    recipient_address text NOT NULL,
    text_body text,
    valid_until_time timestamptz NOT NULL,
    attempt_state text NOT NULL,
    error_code text,
    error_message text,
    raw_outbound text,
    created_at timestamptz NOT NULL,
    sent_at timestamptz,
    ack_at timestamptz,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (attempt_key),
    UNIQUE (attempt_key, message_id),
    UNIQUE (attempt_key, refer_key, message_id),
    UNIQUE (attempt_key, environment, venue, session_name),
    UNIQUE (environment, venue, session_name, venue_business_date, venue_message_id, venue_operation_no),
    CHECK ((operation_type='SEND' AND refer_key IS NULL) OR (operation_type='REFER' AND refer_key IS NOT NULL)),
    CHECK (attempt_no > 0 AND venue_operation_no > 0),
    CHECK (attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','REJECTED','FAILED','UNKNOWN'))
);
COMMENT ON TABLE :"ficc_schema".venue_send_attempts IS 'QtIntake拥有的一次实际上行尝试；原发送或一次Refer，固定发送内容和QT关联；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.attempt_key IS '内部雪花主键，不增加前端ID';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.message_id IS '本次物理发送只对应一个父消息/收件人';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.refer_key IS 'Refer发送时填写，原发送为空';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.operation_type IS 'SEND或REFER';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.attempt_no IS '原发送或本Refer命令内的尝试顺序';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.environment IS '与父消息一致';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.owner_user_id IS '与父消息一致';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.venue IS 'QT或未来Venue';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.session_name IS '实际FIX会话标识，不含密码';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.venue_business_date IS 'Venue消息号唯一范围所用业务日';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.venue_message_id IS 'QT的18044，不能与FICC messageId混淆';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.venue_operation_no IS 'QT的18217；同批新增撤改递增';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.protocol_message_type IS 'QT首期U41';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.trans_type IS '实际上行18045；文字ref仍是N，不能伪装Z';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.sender_address IS '本次实际本方Venue账号';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.recipient_address_type IS '本次实际使用的寻址类型';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.recipient_address IS '实际接收地址；与用户提交原地址分别保留';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.text_body IS '实际发送正文；Refer生成后固定，恢复不重新拼接';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.valid_until_time IS '这次操作生效的发送期限';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.attempt_state IS 'PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、REJECTED、FAILED、UNKNOWN';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.error_code IS '本次尝试错误码';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.error_message IS '本次尝试错误说明';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.raw_outbound IS '实际原始FIX应用报文，仅审计；不含登录报文或凭据';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.created_at IS '发送意图持久化时间，必须在外部发送前';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.sent_at IS '实际发出时间；未知窗口不可补造';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.ack_at IS '最近有效回执时间';
COMMENT ON COLUMN :"ficc_schema".venue_send_attempts.updated_at IS '最近处理时间';

CREATE TABLE :"ficc_schema".venue_refer_attempt_targets (
    attempt_key bigint NOT NULL,
    refer_key bigint NOT NULL,
    quota_id text NOT NULL,
    message_id text NOT NULL,
    venue_client_quote_id text,
    PRIMARY KEY (attempt_key, quota_id)
);
COMMENT ON TABLE :"ficc_schema".venue_refer_attempt_targets IS '物理Refer报文与逻辑逐笔目标的多对多关系，分派部分ACK；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".venue_refer_attempt_targets.attempt_key IS '实际发送尝试';
COMMENT ON COLUMN :"ficc_schema".venue_refer_attempt_targets.refer_key IS '所属撤价命令，与attempt一致';
COMMENT ON COLUMN :"ficc_schema".venue_refer_attempt_targets.quota_id IS '该报文实际覆盖的明细';
COMMENT ON COLUMN :"ficc_schema".venue_refer_attempt_targets.message_id IS '复合外键确保全部来自同一原消息';
COMMENT ON COLUMN :"ficc_schema".venue_refer_attempt_targets.venue_client_quote_id IS '未来原生撤价已取得的18031；TEXT未取得时为空，不伪造';

CREATE TABLE :"ficc_schema".venue_receipts (
    receipt_key bigint NOT NULL,
    attempt_key bigint,
    environment text NOT NULL,
    venue text NOT NULL,
    session_name text NOT NULL,
    venue_business_date date,
    venue_message_id text,
    venue_operation_no integer,
    protocol_message_type text NOT NULL,
    fix_sequence bigint,
    result_code text,
    match_state text NOT NULL,
    apply_state text NOT NULL,
    raw_inbound text NOT NULL,
    received_at timestamptz NOT NULL,
    applied_at timestamptz,
    PRIMARY KEY (receipt_key),
    UNIQUE (receipt_key, attempt_key),
    CHECK ((match_state='MATCHED') = (attempt_key IS NOT NULL)),
    CHECK (match_state IN ('MATCHED','UNMATCHED','AMBIGUOUS')),
    CHECK (apply_state IN ('PENDING','APPLIED','DUPLICATE','CONFLICT'))
);
COMMENT ON TABLE :"ficc_schema".venue_receipts IS '每次收到的原始业务回执；重复/冲突/未关联回执都留事实；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.receipt_key IS '内部雪花主键';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.attempt_key IS '已关联的物理发送；未匹配时为空保留核查';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.environment IS '实际接收环境';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.venue IS '实际Venue';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.session_name IS '实际FIX会话';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.venue_business_date IS '可确定的消息业务日；不猜跨日归属';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.venue_message_id IS '18044原值';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.venue_operation_no IS '18217原值，缺失保留空';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.protocol_message_type IS 'U29、Reject等实际消息类型';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.fix_sequence IS 'FIX 34，辅助审计，不能单独当业务唯一ID';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.result_code IS '11251原值，不将部分失败压成总失败';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.match_state IS 'MATCHED、UNMATCHED、AMBIGUOUS';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.apply_state IS 'PENDING、APPLIED、DUPLICATE、CONFLICT；事实保存与状态应用分离';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.raw_inbound IS '完整原始业务回执，未知字段留作证据，不替代结构化列';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.received_at IS '实际接收时间';
COMMENT ON COLUMN :"ficc_schema".venue_receipts.applied_at IS '合并到业务状态的时间';

CREATE TABLE :"ficc_schema".venue_receipt_details (
    receipt_key bigint NOT NULL,
    detail_no integer NOT NULL,
    routing_type integer,
    routing_id text,
    venue_client_quote_id text,
    venue_quote_id text,
    error_type integer,
    error_message text,
    PRIMARY KEY (receipt_key, detail_no),
    CHECK (detail_no > 0)
);
COMMENT ON TABLE :"ficc_schema".venue_receipt_details IS '回执循环组逐项结构化；保留失败目标、报价ID、处理/聊天错误区别；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.receipt_key IS '原始回执外键';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.detail_no IS '回执循环组中的原顺序，从1开始';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.routing_type IS '216原值，56/ALL不展开成猜测的账号';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.routing_id IS '217原值';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.venue_client_quote_id IS '18031原值；未匹配到本方明细也保留';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.venue_quote_id IS '回执若带Venue报价ID则原样保存';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.error_type IS '18218：1报价处理失败，2报价更新但聊天发送失败；缺省为空';
COMMENT ON COLUMN :"ficc_schema".venue_receipt_details.error_message IS '58原说明';

CREATE TABLE :"ficc_schema".outbound_policies (
    policy_id text NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    current_version bigint NOT NULL,
    revision bigint NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    deleted_at timestamptz,
    PRIMARY KEY (policy_id),
    UNIQUE (policy_id, environment, owner_user_id),
    CHECK (current_version > 0 AND revision > 0)
);
COMMENT ON TABLE :"ficc_schema".outbound_policies IS '用户策略身份及当前版本指针；不用stream，不参与已发送消息重新匹配；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.policy_id IS '对外策略ID';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.environment IS '策略所属环境';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.owner_user_id IS '策略所属用户';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.current_version IS '当前已提交配置版本';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.revision IS '并发修改版本；删除也递增';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.created_at IS '首次创建时间';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.updated_at IS '最近保存/删除时间';
COMMENT ON COLUMN :"ficc_schema".outbound_policies.deleted_at IS '逻辑删除时间；不物理删除历史';

CREATE TABLE :"ficc_schema".outbound_policy_versions (
    policy_id text NOT NULL,
    version bigint NOT NULL,
    name text NOT NULL,
    enabled boolean NOT NULL,
    effective_time timestamptz,
    restored_from_version bigint,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (policy_id, version),
    CHECK (version > 0),
    CHECK (restored_from_version IS NULL OR restored_from_version < version)
);
COMMENT ON TABLE :"ficc_schema".outbound_policy_versions IS '不可变策略配置快照；回滚复制旧配置生成新版本；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.policy_id IS '策略身份外键';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.version IS '该策略内递增版本';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.name IS '当时策略名称';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.enabled IS '当时是否启用';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.effective_time IS '前端选择策略时使用的生效时间';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.restored_from_version IS '回滚来源历史版本，普通保存为空';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.created_by IS '本次配置维护者';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_versions.created_at IS '版本建立时间';

CREATE TABLE :"ficc_schema".outbound_policy_scopes (
    policy_id text NOT NULL,
    version bigint NOT NULL,
    condition_no integer NOT NULL,
    security_id text,
    bond_type text,
    crm_contact_id text,
    crm_org_id text,
    market text,
    side text,
    PRIMARY KEY (policy_id, version, condition_no),
    CHECK (condition_no > 0),
    CHECK (num_nonnulls(security_id,bond_type,crm_contact_id,crm_org_id,market,side) = 1)
);
COMMENT ON TABLE :"ficc_schema".outbound_policy_scopes IS '适用范围的多值条件；有明确列，不用scope JSON或任意键值袋；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.policy_id IS '所属策略';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.version IS '所属不可变版本';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.condition_no IS '该版本中的条件行序号';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.security_id IS '券码条件';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.bond_type IS '债券类型条件';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.crm_contact_id IS '交易员条件，外部逻辑引用';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.crm_org_id IS '机构条件，外部逻辑引用';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.market IS '市场条件';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_scopes.side IS '方向条件';

CREATE TABLE :"ficc_schema".outbound_policy_template_parts (
    policy_id text NOT NULL,
    version bigint NOT NULL,
    part_no integer NOT NULL,
    part_type text NOT NULL,
    field_name text,
    text_value text,
    PRIMARY KEY (policy_id, version, part_no),
    CHECK (part_no > 0),
    CHECK ((part_type='FIELD' AND field_name IS NOT NULL AND text_value IS NULL) OR (part_type='TEXT' AND field_name IS NULL AND text_value IS NOT NULL))
);
COMMENT ON TABLE :"ficc_schema".outbound_policy_template_parts IS 'templateParts按顺序展开，字段片段与固定文字分列；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_template_parts.policy_id IS '所属策略';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_template_parts.version IS '所属不可变版本';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_template_parts.part_no IS '模板片段顺序，从1开始';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_template_parts.part_type IS 'FIELD或TEXT';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_template_parts.field_name IS 'FIELD时的协议字段名，由前端解释';
COMMENT ON COLUMN :"ficc_schema".outbound_policy_template_parts.text_value IS 'TEXT时的固定文字，按原值保存';

CREATE TABLE :"ficc_schema".crm_venue_links (
    link_key bigint NOT NULL,
    environment text NOT NULL,
    venue text NOT NULL,
    address_type text NOT NULL,
    address text NOT NULL,
    institution_credit_code text,
    crm_org_id text,
    crm_contact_id text,
    link_status text NOT NULL,
    evidence_source text NOT NULL,
    evidence_ref text,
    valid_from timestamptz NOT NULL,
    valid_to timestamptz,
    revision bigint NOT NULL,
    created_by text NOT NULL,
    updated_by text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (link_key),
    CHECK (crm_org_id IS NOT NULL OR crm_contact_id IS NOT NULL),
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK (revision > 0),
    CHECK (link_status IN ('CANDIDATE','CONFIRMED','REVOKED'))
);
COMMENT ON TABLE :"ficc_schema".crm_venue_links IS 'CRM与Venue账号关联；不要求发送前必须有CRM，不改已有QT别名目录；写入方：CRM关联维护流程';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.link_key IS '内部雪花主键';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.environment IS '严格区分PRL与生产';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.venue IS 'QT或未来其他Venue';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.address_type IS 'QT关联优先以稳定NickID记录；其他地址由现有目录互转';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.address IS 'Venue账号原值，不存凭据';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.institution_credit_code IS '当时已知机构信用代码';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.crm_org_id IS 'CRM机构ID，仅逻辑引用';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.crm_contact_id IS 'CRM人员ID，仅逻辑引用';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.link_status IS 'CANDIDATE、CONFIRMED、REVOKED';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.evidence_source IS '目录/人工等关联依据类别';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.evidence_ref IS '可追溯的依据编号，不存完整敏感日志';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.valid_from IS '关联有效起点';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.valid_to IS '有效终点，当前有效为空';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.revision IS '并发维护版本';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.created_by IS '建立者';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.updated_by IS '最近维护者';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.created_at IS '建立时间';
COMMENT ON COLUMN :"ficc_schema".crm_venue_links.updated_at IS '最近修改时间';
ALTER TABLE :"ficc_schema".outbound_messages ADD CONSTRAINT fk_uplink_01
    FOREIGN KEY (request_key, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_requests (request_key, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_quotas ADD CONSTRAINT fk_uplink_02
    FOREIGN KEY (message_id) REFERENCES :"ficc_schema".outbound_messages (message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_message_sources ADD CONSTRAINT fk_uplink_03
    FOREIGN KEY (message_id) REFERENCES :"ficc_schema".outbound_messages (message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_refer_commands ADD CONSTRAINT fk_uplink_04
    FOREIGN KEY (request_key, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_requests (request_key, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_refer_commands ADD CONSTRAINT fk_uplink_05
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_refer_targets ADD CONSTRAINT fk_uplink_06
    FOREIGN KEY (refer_key, message_id) REFERENCES :"ficc_schema".outbound_refer_commands (refer_key, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_refer_targets ADD CONSTRAINT fk_uplink_07
    FOREIGN KEY (quota_id, message_id) REFERENCES :"ficc_schema".outbound_quotas (quota_id, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_refer_targets ADD CONSTRAINT fk_uplink_08
    FOREIGN KEY (reused_refer_key, quota_id) REFERENCES :"ficc_schema".outbound_refer_targets (refer_key, quota_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_request_results ADD CONSTRAINT fk_uplink_09
    FOREIGN KEY (request_key, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_requests (request_key, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_request_results ADD CONSTRAINT fk_uplink_10
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_request_results ADD CONSTRAINT fk_uplink_11
    FOREIGN KEY (quota_id, message_id) REFERENCES :"ficc_schema".outbound_quotas (quota_id, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_events ADD CONSTRAINT fk_uplink_12
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_events ADD CONSTRAINT fk_uplink_13
    FOREIGN KEY (quota_id, message_id) REFERENCES :"ficc_schema".outbound_quotas (quota_id, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".venue_send_attempts ADD CONSTRAINT fk_uplink_14
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".venue_send_attempts ADD CONSTRAINT fk_uplink_15
    FOREIGN KEY (refer_key, message_id) REFERENCES :"ficc_schema".outbound_refer_commands (refer_key, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".venue_refer_attempt_targets ADD CONSTRAINT fk_uplink_16
    FOREIGN KEY (attempt_key, refer_key, message_id) REFERENCES :"ficc_schema".venue_send_attempts (attempt_key, refer_key, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".venue_refer_attempt_targets ADD CONSTRAINT fk_uplink_17
    FOREIGN KEY (refer_key, quota_id, message_id) REFERENCES :"ficc_schema".outbound_refer_targets (refer_key, quota_id, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".venue_receipts ADD CONSTRAINT fk_uplink_18
    FOREIGN KEY (attempt_key, environment, venue, session_name) REFERENCES :"ficc_schema".venue_send_attempts (attempt_key, environment, venue, session_name)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_events ADD CONSTRAINT fk_uplink_19
    FOREIGN KEY (source_attempt_key, message_id) REFERENCES :"ficc_schema".venue_send_attempts (attempt_key, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_events ADD CONSTRAINT fk_uplink_20
    FOREIGN KEY (source_receipt_key, source_attempt_key) REFERENCES :"ficc_schema".venue_receipts (receipt_key, attempt_key)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".venue_receipt_details ADD CONSTRAINT fk_uplink_21
    FOREIGN KEY (receipt_key) REFERENCES :"ficc_schema".venue_receipts (receipt_key)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_policy_versions ADD CONSTRAINT fk_uplink_22
    FOREIGN KEY (policy_id) REFERENCES :"ficc_schema".outbound_policies (policy_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_policy_versions ADD CONSTRAINT fk_uplink_23
    FOREIGN KEY (policy_id, restored_from_version) REFERENCES :"ficc_schema".outbound_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_policies ADD CONSTRAINT fk_uplink_24
    FOREIGN KEY (policy_id, current_version) REFERENCES :"ficc_schema".outbound_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE :"ficc_schema".outbound_request_results ADD CONSTRAINT fk_uplink_25
    FOREIGN KEY (result_policy_id, environment, owner_user_id) REFERENCES :"ficc_schema".outbound_policies (policy_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_request_results ADD CONSTRAINT fk_uplink_26
    FOREIGN KEY (result_policy_id, result_policy_version) REFERENCES :"ficc_schema".outbound_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_policy_scopes ADD CONSTRAINT fk_uplink_27
    FOREIGN KEY (policy_id, version) REFERENCES :"ficc_schema".outbound_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".outbound_policy_template_parts ADD CONSTRAINT fk_uplink_28
    FOREIGN KEY (policy_id, version) REFERENCES :"ficc_schema".outbound_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
CREATE UNIQUE INDEX uq_refer_inflight ON :"ficc_schema".outbound_refer_targets (quota_id) WHERE execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN');
CREATE UNIQUE INDEX uq_send_attempt_no ON :"ficc_schema".venue_send_attempts (message_id, attempt_no) WHERE refer_key IS NULL;
CREATE UNIQUE INDEX uq_refer_attempt_no ON :"ficc_schema".venue_send_attempts (refer_key, attempt_no) WHERE refer_key IS NOT NULL;
CREATE UNIQUE INDEX uq_crm_venue_current ON :"ficc_schema".crm_venue_links (environment, venue, address_type, address) WHERE link_status='CONFIRMED' AND valid_to IS NULL;
CREATE INDEX ix_msg_owner_time ON :"ficc_schema".outbound_messages (environment, owner_user_id, (COALESCE(sent_at,created_at)) DESC, message_id DESC);
CREATE INDEX ix_msg_owner_state ON :"ficc_schema".outbound_messages (environment, owner_user_id, send_state, (COALESCE(sent_at,created_at)) DESC, message_id DESC);
CREATE INDEX ix_quota_security ON :"ficc_schema".outbound_quotas (security_id, message_id, quota_id);
CREATE INDEX ix_source_quote ON :"ficc_schema".outbound_message_sources (source_quote_id, message_id);
CREATE INDEX ix_refer_message ON :"ficc_schema".outbound_refer_commands (message_id, created_at DESC);
CREATE INDEX ix_refer_target_quota ON :"ficc_schema".outbound_refer_targets (quota_id, created_at DESC);
CREATE INDEX ix_parse_recovery ON :"ficc_schema".outbound_messages (parse_next_attempt_at, message_id) WHERE parse_status IN ('PENDING','FAILED');
CREATE INDEX ix_send_recovery ON :"ficc_schema".venue_send_attempts (attempt_state, updated_at, attempt_key) WHERE attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN');
CREATE INDEX ix_receipt_match ON :"ficc_schema".venue_receipts (environment, venue, session_name, venue_business_date, venue_message_id, venue_operation_no);
CREATE INDEX ix_receipt_recovery ON :"ficc_schema".venue_receipts (received_at, receipt_key) WHERE apply_state='PENDING';
CREATE INDEX ix_event_recovery ON :"ficc_schema".outbound_events (environment, owner_user_id, user_sequence) WHERE output_state='PENDING';
CREATE INDEX ix_policy_owner ON :"ficc_schema".outbound_policies (environment, owner_user_id, updated_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX ix_crm_reverse ON :"ficc_schema".crm_venue_links (crm_org_id, crm_contact_id, environment, venue);
CREATE INDEX ix_uplink_fk_01 ON :"ficc_schema".outbound_messages (request_key, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_04 ON :"ficc_schema".outbound_refer_commands (request_key, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_05 ON :"ficc_schema".outbound_refer_commands (message_id, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_06 ON :"ficc_schema".outbound_refer_targets (refer_key, message_id);
CREATE INDEX ix_uplink_fk_07 ON :"ficc_schema".outbound_refer_targets (quota_id, message_id);
CREATE INDEX ix_uplink_fk_08 ON :"ficc_schema".outbound_refer_targets (reused_refer_key, quota_id);
CREATE INDEX ix_uplink_fk_09 ON :"ficc_schema".outbound_request_results (request_key, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_10 ON :"ficc_schema".outbound_request_results (message_id, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_11 ON :"ficc_schema".outbound_request_results (quota_id, message_id);
CREATE INDEX ix_uplink_fk_12 ON :"ficc_schema".outbound_events (message_id, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_13 ON :"ficc_schema".outbound_events (quota_id, message_id);
CREATE INDEX ix_uplink_fk_14 ON :"ficc_schema".venue_send_attempts (message_id, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_15 ON :"ficc_schema".venue_send_attempts (refer_key, message_id);
CREATE INDEX ix_uplink_fk_16 ON :"ficc_schema".venue_refer_attempt_targets (attempt_key, refer_key, message_id);
CREATE INDEX ix_uplink_fk_17 ON :"ficc_schema".venue_refer_attempt_targets (refer_key, quota_id, message_id);
CREATE INDEX ix_uplink_fk_18 ON :"ficc_schema".venue_receipts (attempt_key, environment, venue, session_name);
CREATE INDEX ix_uplink_fk_19 ON :"ficc_schema".outbound_events (source_attempt_key, message_id);
CREATE INDEX ix_uplink_fk_20 ON :"ficc_schema".outbound_events (source_receipt_key, source_attempt_key);
CREATE INDEX ix_uplink_fk_23 ON :"ficc_schema".outbound_policy_versions (policy_id, restored_from_version);
CREATE INDEX ix_uplink_fk_24 ON :"ficc_schema".outbound_policies (policy_id, current_version);
CREATE INDEX ix_uplink_fk_25 ON :"ficc_schema".outbound_request_results (result_policy_id, environment, owner_user_id);
CREATE INDEX ix_uplink_fk_26 ON :"ficc_schema".outbound_request_results (result_policy_id, result_policy_version);

-- 仅供审阅；运行迁移须另行评审并真实验证。
ROLLBACK;
