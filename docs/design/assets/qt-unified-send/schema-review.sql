-- 设计评审专用，未实施，不是部署迁移脚本。
BEGIN;
-- Negotiation目标列式结构，尚未实施。schema来自部署配置；本文件不可用于直接升级。
CREATE TABLE :"ficc_schema".negotiation_requests (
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
    response jsonb,
    PRIMARY KEY (request_key),
    UNIQUE (environment, owner_user_id, request_id),
    UNIQUE (request_key, environment, owner_user_id),
    CHECK (input_count > 0),
    CHECK (request_state IN ('PROCESSING','COMPLETED','FAILED')),
    CHECK (request_state = 'PROCESSING' OR (response IS NOT NULL AND completed_at IS NOT NULL))
);
COMMENT ON TABLE :"ficc_schema".negotiation_requests IS '一次客户端请求及幂等凭据；发送、Refer、策略写操作共用，不替代messageId；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.request_key IS '内部雪花主键，不新增前端ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.environment IS '部署环境；不由请求任意指定';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.owner_user_id IS '登录STC用户ID；与环境、request_id共同界定重试';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.request_id IS '客户端requestId原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.topic IS '原请求主题，换入口不能沿用同请求号改变内容';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.fingerprint_version IS '规范化规则版本；保证升级后仍能核查原请求';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.request_fingerprint IS '完整输入的规范化摘要，仅用于内容一致性，不用于生成ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.request_state IS 'PROCESSING、COMPLETED、FAILED；不是QT发送结果';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.input_count IS '原输入项数，保留批量顺序及完整应答判定';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.created_at IS '首次收到请求时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.completed_at IS '首次受理结果已持久保存的时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_requests.response IS '第一次完整协议应答；处理完成时保存，此后不覆盖。仅为幂等重试快照，不作业务查询数据源';

CREATE TABLE :"ficc_schema".negotiation_messages (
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
    source_quote_ids text[] NOT NULL,
    requested_valid_until timestamptz,
    valid_until_time timestamptz NOT NULL,
    state text NOT NULL,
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
    CHECK (state IN ('ACCEPTED','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN'))
);
COMMENT ON TABLE :"ficc_schema".negotiation_messages IS '一段确认正文×一个收件人的父消息；发送和解析当前状态；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.message_id IS '对外messageId，持久保存且不可变';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.request_key IS '原发送请求外键；Refer请求另存，不覆盖它';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.input_no IS '原messages数组位置，从1开始';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.environment IS '与原请求相同；复合外键防跨环境引用';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.owner_user_id IS '消息所属STC用户；复合外键防串用户';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.owner_user_name IS '发送时STC用户名快照，便于历史展示';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.venue IS 'QT；后续Venue沿用此列，不复用QT专有编号';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.sender_address_type IS '实际本方地址类型';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.sender_address IS '受理时确定的本方Venue账号，重启不重新选发件人';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_address_type IS '提交的QT_NICK_ID或QT_NUMBER';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_address IS '用户确认的收件地址；不得被刷新目录覆盖';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_institution_name IS '发送时对手机构名快照；没有CRM也可发送';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_contact_name IS '发送时对手姓名快照';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_credit_code IS '当时已知机构统一社会信用代码';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_crm_org_id IS '当时CRM机构关联，仅逻辑引用，可空';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.recipient_crm_contact_id IS '当时CRM人员关联，仅逻辑引用，可空';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.text_body IS '用户确认的完整文本；不是JSON容器';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.source_quote_ids IS '对应sourceQuoteIds；按提交顺序保存来源站内报价ID，无来源用空数组；逻辑关联';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.requested_valid_until IS '请求中是否显式给validUntilTime及其原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.valid_until_time IS '实际发送截止时间；省略时首次受理加30分钟，重试不延长；不是报价到期时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.state IS 'ACCEPTED、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、PARTIAL、REJECTED、FAILED、UNKNOWN';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.send_error_code IS '当前发送错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.send_error_message IS '当前发送错误说明';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.venue_error_code IS '原QT或其他Venue错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.elements_source IS 'PARSER或CLIENT；不是报价来源机构';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_status IS 'PENDING、READY、EMPTY、FAILED、NOT_REQUIRED';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_error_code IS '解析错误码，与发送错误分离';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_error_message IS '解析错误说明';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_business_date IS '首次受理业务日；跨日未完成解析标记失败，不改用新日期猜算';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_timezone IS '解析日期上下文时区；首期Asia/Shanghai';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_attempt_count IS '已尝试解析次数，初值0';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.parse_next_attempt_at IS '预留恢复调度字段；不表示支持FAILED自动重解析';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.revision IS '消息自身版本，初始1；仅正文发送结果、解析进度等消息自身内容变化时递增；单笔Refer不递增此值';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.created_at IS '提交时间，对应createTime';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.sent_at IS '首次明确实际发出时间，对应sentTime';
COMMENT ON COLUMN :"ficc_schema".negotiation_messages.updated_at IS '最近状态/要素变更时间';

CREATE TABLE :"ficc_schema".negotiation_quotes (
    quote_id text NOT NULL,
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
    quote_state text NOT NULL,
    revision bigint NOT NULL,
    latest_operation_key bigint,
    refer_error_code text,
    refer_error_message text,
    refer_venue_error_code text,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (quote_id),
    UNIQUE (message_id, quote_no),
    UNIQUE (quote_id, message_id),
    CHECK (quote_no > 0),
    CHECK (side IS NULL OR side IN ('1','2')),
    CHECK (quantity IS NULL OR quantity >= 0),
    CHECK (quote_state IN ('PENDING_SEND','ACTIVE','SEND_FAILED','SEND_UNKNOWN','REFER_PENDING','REFER_UNKNOWN','REFERRED')),
    CHECK (revision > 0)
);
COMMENT ON TABLE :"ficc_schema".negotiation_quotes IS '一笔外发报价明细；NegotiationQuote独立领域对象，关联一条原消息，独立于站内quotes表；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.quote_id IS '对外quoteId，标识NegotiationQuote；旧标识值迁移保留，不与站内quotes记录混用';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.message_id IS '父消息外键，不重复存正文或收件人';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.quote_no IS '首次采用的组内顺序，从1开始；不作为报价ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.security_id IS '券码，含市场后缀；未识别保留空';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.side IS '1 Bid、2 Ofr；未知为空';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.quote_type IS '沿用现有价格类型，不混用QT的价格类型枚举';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.yield_type IS '沿用现有到期/行权收益率口径';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.price IS '报价数值；保留十进制精度，缺失为空，不用0或浮点数代替';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.quantity IS '报量原数值；保留精度，与quantity_unit共同解释';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.quantity_unit IS 'WAN等原协议单位；不无声换算';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.currency IS '已知币种，未给不猜补';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.trade_date IS '该笔交易日期';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.settl_type IS '清算速度原协议值';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.settlement_date IS '明确清算日期，可与特殊清算速度并存';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.refer_error_code IS '本笔Refer错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.refer_error_message IS '当前报价需展示的最近Refer失败或未知说明；与对应操作结果同事务更新，成功清空；操作历史错误不删除';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.refer_venue_error_code IS '本笔Venue原始错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.created_at IS '明细首次建立时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.updated_at IS '该明细最近状态更新时间';

CREATE TABLE :"ficc_schema".negotiation_quote_operations (
    operation_key bigint NOT NULL,
    request_key bigint NOT NULL,
    input_no integer NOT NULL,
    message_id text NOT NULL,
    quote_id text NOT NULL,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    target_no integer NOT NULL,
    selection_scope text NOT NULL,
    valid_until_time timestamptz NOT NULL,
    reused_operation_key bigint,
    operation_type text NOT NULL,
    execution_state text NOT NULL,
    error_code text,
    error_message text,
    venue_error_code text,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (operation_key),
    UNIQUE (request_key, input_no, quote_id),
    UNIQUE (request_key, input_no, target_no),
    UNIQUE (operation_key, quote_id),
    UNIQUE (operation_key, quote_id, message_id, request_key, input_no),
    CHECK (input_no > 0 AND target_no > 0),
    CHECK (selection_scope IN ('ALL','SELECTED')),
    CHECK (operation_type = 'REFER'),
    CHECK (reused_operation_key IS NULL OR reused_operation_key <> operation_key),
    CHECK ((execution_state='REUSED') = (reused_operation_key IS NOT NULL)),
    CHECK (execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN','REUSED'))
);
COMMENT ON TABLE :"ficc_schema".negotiation_quote_operations IS 'QuoteOperation：一笔报价的一次操作请求；首期REFER，包含复用请求留痕；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.operation_key IS 'QuoteOperation内部主键；不新增客户端必填ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.request_key IS '本次Refer请求，幂等及首次应答由请求记录负责';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.input_no IS '原targets数组位置，从1开始';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.message_id IS '目标所在原消息';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.quote_id IS '目标外发报价，不是站内quoteId';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.environment IS '与请求及消息同环境';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.owner_user_id IS '与请求及消息同用户';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.target_no IS '该输入项内固定的目标顺序';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.selection_scope IS 'ALL或SELECTED；仅留痕原选择方式，实际范围以本次已保存行集合为准';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.valid_until_time IS '本次撤价期限，同输入项各行一致；不沿用旧发送期限';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.reused_operation_key IS '直接引用同quoteId的原实际执行记录，不形成复用链';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.execution_state IS '操作执行事实，不是报价第二套业务状态；内部PENDING/DISPATCHING/AWAITING_RESULT及结果、REUSED均留痕';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.error_code IS '本笔执行错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.error_message IS '本笔执行错误说明';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.venue_error_code IS '原Venue错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.created_at IS '目标集合固定并持久受理时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.updated_at IS '本笔最近处理时间';

CREATE TABLE :"ficc_schema".negotiation_events (
    event_key bigint NOT NULL,
    message_id text NOT NULL,
    quote_id text,
    source_attempt_key bigint,
    source_receipt_key bigint,
    source_receipt_detail_no integer,
    environment text NOT NULL,
    owner_user_id text NOT NULL,
    user_sequence bigint NOT NULL,
    entity_type text NOT NULL,
    message_revision bigint,
    quote_revision bigint,
    source_operation_key bigint,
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
    UNIQUE (quote_id, quote_revision, change_no),
    CHECK (user_sequence > 0 AND change_no > 0),
    CHECK ((entity_type='MESSAGE' AND quote_id IS NULL AND quote_revision IS NULL
            AND message_revision IS NOT NULL AND message_revision > 0
            AND event_type IN ('MESSAGE_CREATED','MESSAGE_STATE','PARSE_STATE'))
        OR (entity_type='QUOTE' AND quote_id IS NOT NULL AND message_revision IS NULL
            AND quote_revision IS NOT NULL AND quote_revision > 0
            AND event_type IN ('QUOTE_CREATED','QUOTE_STATE','QUOTE_UPDATED'))),
    CHECK (source_operation_key IS NULL OR entity_type='QUOTE'),
    CHECK (source_receipt_key IS NULL OR source_attempt_key IS NOT NULL),
    CHECK ((source_receipt_key IS NULL) = (source_receipt_detail_no IS NULL)),
    CHECK (output_state IN ('PENDING','PUBLISHED','SUPPRESSED'))
);
COMMENT ON TABLE :"ficc_schema".negotiation_events IS '状态变化事实及后台输出恢复依据；不存整个消息JSON快照；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.event_key IS '内部雪花主键，非全局业务排序锁';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.message_id IS '父消息';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.quote_id IS 'QUOTE事件必须填写；MESSAGE事件为空；与message_id组合FK确保归属';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.source_attempt_key IS '实际发送来源；初始受理和解析为空，发送ACK驱动时填写';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.source_receipt_key IS '实际ACK来源；ACK驱动时同事务保存关联，其他变化为空';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.source_receipt_detail_no IS '对应回执行；整体ACK引起变化时指第1行，逐笔结果指实际明细行';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.environment IS '与消息相同，支持按用户补消息';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.owner_user_id IS '事件归属用户';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.user_sequence IS '同用户/环境的有序流水，后台批量分配，不跨用户竞争';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.message_revision IS 'MESSAGE事件的消息版本；QUOTE事件为空，不因报价变化推进父消息版本';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.change_no IS '同一对象版本内的事件次序；唯一性按各自对象和revision约束';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.event_type IS 'MESSAGE_CREATED/MESSAGE_STATE/PARSE_STATE或QUOTE_CREATED/QUOTE_STATE/QUOTE_UPDATED，与entity_type匹配';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.previous_state IS '本领域对象变化前状态；Parser事件填写解析状态，创建事件可空';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.new_state IS '本领域对象变化后状态；QUOTE事件只写quote_state，不写操作execution_state';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.error_code IS '该次变化的错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.error_message IS '该次变化的说明';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.venue_error_code IS '该次原Venue错误';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.occurred_at IS '业务变化时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.output_state IS 'PENDING/PUBLISHED/SUPPRESSED；SUPPRESSED表示中间阶段已记录但不单独触发客户端推送，不等于丢弃操作记录';
COMMENT ON COLUMN :"ficc_schema".negotiation_events.published_at IS '输出完成时间';

CREATE TABLE :"ficc_schema".negotiation_send_attempts (
    attempt_key bigint NOT NULL,
    message_id text NOT NULL,
    request_key bigint NOT NULL,
    input_no integer NOT NULL,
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
    UNIQUE (attempt_key, message_id, request_key, input_no, operation_type),
    UNIQUE (attempt_key, environment, venue, session_name),
    UNIQUE (environment, venue, session_name, venue_business_date, venue_message_id, venue_operation_no),
    CHECK (operation_type IN ('SEND','REFER')),
    CHECK (input_no > 0 AND attempt_no > 0 AND venue_operation_no > 0),
    CHECK (attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','VENUE_ACCEPTED','PARTIAL','REJECTED','FAILED','UNKNOWN'))
);
COMMENT ON TABLE :"ficc_schema".negotiation_send_attempts IS 'QtIntake拥有的一次实际上行尝试；原发送或一次Refer，固定发送内容和QT关联；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.attempt_key IS '内部雪花主键，不增加前端ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.message_id IS '本次物理发送只对应一个父消息/收件人';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.request_key IS '本次发送或Refer的客户端请求';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.input_no IS '原messages或targets输入位置';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.operation_type IS 'SEND或REFER';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.attempt_no IS '同请求输入项内实际发送顺序，包含拆分报文及允许的重试';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.environment IS '与父消息一致';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.owner_user_id IS '与父消息一致';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.venue IS 'QT或未来Venue';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.session_name IS '实际FIX会话标识，不含密码';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.venue_business_date IS 'Venue消息号唯一范围所用业务日';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.venue_message_id IS 'QT的18044，不能与FICC messageId混淆';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.venue_operation_no IS 'QT的18217；同批新增撤改递增';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.protocol_message_type IS 'QT首期U41';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.trans_type IS '实际上行18045；文字ref仍是N，不能伪装Z';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.sender_address IS '本次实际本方Venue账号';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.recipient_address_type IS '本次实际使用的寻址类型';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.recipient_address IS '实际接收地址；与用户提交原地址分别保留';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.text_body IS '实际发送正文；Refer生成后固定，恢复不重新拼接';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.valid_until_time IS '这次操作生效的发送期限';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.attempt_state IS 'PENDING、DISPATCHING、AWAITING_RESULT、VENUE_ACCEPTED、PARTIAL、REJECTED、FAILED、UNKNOWN';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.error_code IS '本次尝试错误码';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.error_message IS '本次尝试错误说明';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.raw_outbound IS '实际原始FIX应用报文，仅审计；不含登录报文或凭据';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.created_at IS '发送意图持久化时间，必须在外部发送前';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.sent_at IS '实际发出时间；未知窗口不可补造';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.ack_at IS '最近有效回执时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_attempts.updated_at IS '最近处理时间';

CREATE TABLE :"ficc_schema".negotiation_send_targets (
    attempt_key bigint NOT NULL,
    operation_key bigint NOT NULL,
    quote_id text NOT NULL,
    message_id text NOT NULL,
    request_key bigint NOT NULL,
    input_no integer NOT NULL,
    operation_type text NOT NULL,
    venue_client_quote_id text,
    PRIMARY KEY (attempt_key, quote_id),
    CHECK (operation_type='REFER')
);
COMMENT ON TABLE :"ficc_schema".negotiation_send_targets IS '一次实际撤价报文覆盖的逐笔目标；支持一组拆开发送及部分回执；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.attempt_key IS '实际发送记录';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.operation_key IS '对应的一笔撤价记录';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.quote_id IS '该报文覆盖的外发报价';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.message_id IS '复合外键保证同一原消息';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.request_key IS '复合外键保证同一撤价请求';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.input_no IS '复合外键保证同一输入项';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.operation_type IS '固定REFER；不能绑定到新增发送';
COMMENT ON COLUMN :"ficc_schema".negotiation_send_targets.venue_client_quote_id IS '已取得的QT 18031；TEXT没有时为空，不伪造';

CREATE TABLE :"ficc_schema".negotiation_receipts (
    receipt_key bigint NOT NULL,
    detail_no integer NOT NULL,
    detail_count integer NOT NULL,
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
    raw_inbound text,
    routing_type integer,
    routing_id text,
    venue_client_quote_id text,
    venue_quote_id text,
    error_type integer,
    error_message text,
    received_at timestamptz NOT NULL,
    applied_at timestamptz,
    PRIMARY KEY (receipt_key, detail_no),
    UNIQUE (receipt_key, detail_no, attempt_key),
    CHECK (detail_no > 0 AND detail_count >= 0 AND ((detail_count=0 AND detail_no=1) OR (detail_count>0 AND detail_no<=detail_count))),
    CHECK ((detail_no=1) = (raw_inbound IS NOT NULL)),
    CHECK ((match_state='MATCHED') = (attempt_key IS NOT NULL)),
    CHECK (match_state IN ('MATCHED','UNMATCHED','AMBIGUOUS')),
    CHECK (apply_state IN ('PENDING','APPLIED','DUPLICATE','CONFLICT'))
);
COMMENT ON TABLE :"ficc_schema".negotiation_receipts IS '每次收到的原始业务回执；重复/冲突/未关联回执都留事实；写入方：QtIntake';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.receipt_key IS '一次收到的ACK编号，多行共享；重复收到另分配编号保留事实';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.detail_no IS '循环组原顺序，从1开始；无明细时为1';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.detail_count IS '原ACK明细数量；没有明细为0';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.attempt_key IS '已关联的物理发送；未匹配时为空保留核查';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.environment IS '实际接收环境';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.venue IS '实际Venue';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.session_name IS '实际FIX会话';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.venue_business_date IS '可确定的消息业务日；不猜跨日归属';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.venue_message_id IS '18044原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.venue_operation_no IS '18217原值，缺失保留空';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.protocol_message_type IS 'U29、Reject等实际消息类型';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.fix_sequence IS 'FIX 34，辅助审计，不能单独当业务唯一ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.result_code IS '11251原值，不将部分失败压成总失败';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.match_state IS 'MATCHED、UNMATCHED、AMBIGUOUS';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.apply_state IS 'PENDING、APPLIED、DUPLICATE、CONFLICT；事实保存与状态应用分离';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.raw_inbound IS '完整原始业务回执只在detail_no=1保存；其他行同receipt_key读取，避免重复大正文';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.routing_type IS 'QT 216原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.routing_id IS 'QT 217原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.venue_client_quote_id IS 'QT 18031原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.venue_quote_id IS '回执若带Venue报价ID则保留原值';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.error_type IS 'QT 18218原值，区分报价处理与聊天发送失败';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.error_message IS 'QT 58原说明；没有逐笔字段时为空';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.received_at IS '实际接收时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_receipts.applied_at IS '合并到业务状态的时间';

CREATE TABLE :"ficc_schema".negotiation_policies (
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
COMMENT ON TABLE :"ficc_schema".negotiation_policies IS '用户策略身份及当前版本指针；不用stream，不参与已发送消息重新匹配；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.policy_id IS '对外策略ID';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.environment IS '策略所属环境';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.owner_user_id IS '策略所属用户';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.current_version IS '当前已提交配置版本';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.revision IS '并发修改版本；删除也递增';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.created_at IS '首次创建时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.updated_at IS '最近保存/删除时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_policies.deleted_at IS '逻辑删除时间；不物理删除历史';

CREATE TABLE :"ficc_schema".negotiation_policy_versions (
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
COMMENT ON TABLE :"ficc_schema".negotiation_policy_versions IS '不可变策略配置快照；回滚复制旧配置生成新版本；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.policy_id IS '策略身份外键';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.version IS '该策略内递增版本';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.name IS '当时策略名称';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.enabled IS '当时是否启用';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.effective_time IS '前端选择策略时使用的生效时间';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.restored_from_version IS '回滚来源历史版本，普通保存为空';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.created_by IS '本次配置维护者';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_versions.created_at IS '版本建立时间';

CREATE TABLE :"ficc_schema".negotiation_policy_scopes (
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
COMMENT ON TABLE :"ficc_schema".negotiation_policy_scopes IS '适用范围的多值条件；有明确列，不用scope JSON或任意键值袋；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.policy_id IS '所属策略';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.version IS '所属不可变版本';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.condition_no IS '该版本中的条件行序号';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.security_id IS '券码条件';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.bond_type IS '债券类型条件';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.crm_contact_id IS '交易员条件，外部逻辑引用';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.crm_org_id IS '机构条件，外部逻辑引用';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.market IS '市场条件';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_scopes.side IS '方向条件';

CREATE TABLE :"ficc_schema".negotiation_policy_template_parts (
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
COMMENT ON TABLE :"ficc_schema".negotiation_policy_template_parts IS 'templateParts按顺序展开，字段片段与固定文字分列；写入方：QuoteSvr';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_template_parts.policy_id IS '所属策略';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_template_parts.version IS '所属不可变版本';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_template_parts.part_no IS '模板片段顺序，从1开始';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_template_parts.part_type IS 'FIELD或TEXT';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_template_parts.field_name IS 'FIELD时的协议字段名，由前端解释';
COMMENT ON COLUMN :"ficc_schema".negotiation_policy_template_parts.text_value IS 'TEXT时的固定文字，按原值保存';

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
ALTER TABLE :"ficc_schema".negotiation_messages ADD CONSTRAINT fk_negotiation_01
    FOREIGN KEY (request_key, environment, owner_user_id) REFERENCES :"ficc_schema".negotiation_requests (request_key, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_quotes ADD CONSTRAINT fk_negotiation_02
    FOREIGN KEY (message_id) REFERENCES :"ficc_schema".negotiation_messages (message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_quote_operations ADD CONSTRAINT fk_negotiation_03
    FOREIGN KEY (request_key, environment, owner_user_id) REFERENCES :"ficc_schema".negotiation_requests (request_key, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_quote_operations ADD CONSTRAINT fk_negotiation_04
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".negotiation_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_quote_operations ADD CONSTRAINT fk_negotiation_05
    FOREIGN KEY (quote_id, message_id) REFERENCES :"ficc_schema".negotiation_quotes (quote_id, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_quote_operations ADD CONSTRAINT fk_negotiation_06
    FOREIGN KEY (reused_operation_key, quote_id) REFERENCES :"ficc_schema".negotiation_quote_operations (operation_key, quote_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_events ADD CONSTRAINT fk_negotiation_07
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".negotiation_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_events ADD CONSTRAINT fk_negotiation_08
    FOREIGN KEY (quote_id, message_id) REFERENCES :"ficc_schema".negotiation_quotes (quote_id, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_send_attempts ADD CONSTRAINT fk_negotiation_09
    FOREIGN KEY (message_id, environment, owner_user_id) REFERENCES :"ficc_schema".negotiation_messages (message_id, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_send_attempts ADD CONSTRAINT fk_negotiation_10
    FOREIGN KEY (request_key, environment, owner_user_id) REFERENCES :"ficc_schema".negotiation_requests (request_key, environment, owner_user_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_send_targets ADD CONSTRAINT fk_negotiation_11
    FOREIGN KEY (attempt_key, message_id, request_key, input_no, operation_type) REFERENCES :"ficc_schema".negotiation_send_attempts (attempt_key, message_id, request_key, input_no, operation_type)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_send_targets ADD CONSTRAINT fk_negotiation_12
    FOREIGN KEY (operation_key, quote_id, message_id, request_key, input_no) REFERENCES :"ficc_schema".negotiation_quote_operations (operation_key, quote_id, message_id, request_key, input_no)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_receipts ADD CONSTRAINT fk_negotiation_13
    FOREIGN KEY (attempt_key, environment, venue, session_name) REFERENCES :"ficc_schema".negotiation_send_attempts (attempt_key, environment, venue, session_name)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_events ADD CONSTRAINT fk_negotiation_14
    FOREIGN KEY (source_attempt_key, message_id) REFERENCES :"ficc_schema".negotiation_send_attempts (attempt_key, message_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_events ADD CONSTRAINT fk_negotiation_15
    FOREIGN KEY (source_receipt_key, source_receipt_detail_no, source_attempt_key) REFERENCES :"ficc_schema".negotiation_receipts (receipt_key, detail_no, attempt_key)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_policy_versions ADD CONSTRAINT fk_negotiation_16
    FOREIGN KEY (policy_id) REFERENCES :"ficc_schema".negotiation_policies (policy_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_policy_versions ADD CONSTRAINT fk_negotiation_17
    FOREIGN KEY (policy_id, restored_from_version) REFERENCES :"ficc_schema".negotiation_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
-- TBase分片表不支持延迟外键；避免与fk_negotiation_16形成循环依赖。
-- current_version由QuoteSendPolicyStore在同一事务内写入版本并维护；保留版本到策略的fk_negotiation_16。
-- 已有原生PG中的额外fk_negotiation_18不在启动时主动删除，禁止直接SQL写入不存在的版本。
ALTER TABLE :"ficc_schema".negotiation_policy_scopes ADD CONSTRAINT fk_negotiation_19
    FOREIGN KEY (policy_id, version) REFERENCES :"ficc_schema".negotiation_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_policy_template_parts ADD CONSTRAINT fk_negotiation_20
    FOREIGN KEY (policy_id, version) REFERENCES :"ficc_schema".negotiation_policy_versions (policy_id, version)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
CREATE UNIQUE INDEX uq_negotiation_quote_operation_inflight ON :"ficc_schema".negotiation_quote_operations USING btree (quote_id) WHERE execution_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN');
CREATE UNIQUE INDEX uq_negotiation_send_attempt_no ON :"ficc_schema".negotiation_send_attempts USING btree (request_key, input_no, attempt_no);
CREATE UNIQUE INDEX uq_crm_venue_current ON :"ficc_schema".crm_venue_links USING btree (environment, venue, address_type, address) WHERE link_status='CONFIRMED' AND valid_to IS NULL;
CREATE INDEX ix_negotiation_msg_owner_time ON :"ficc_schema".negotiation_messages USING btree (environment, owner_user_id, (COALESCE(sent_at,created_at)) DESC, message_id DESC);
CREATE INDEX ix_negotiation_msg_owner_state ON :"ficc_schema".negotiation_messages USING btree (environment, owner_user_id, state, (COALESCE(sent_at,created_at)) DESC, message_id DESC);
CREATE INDEX ix_negotiation_quote_security ON :"ficc_schema".negotiation_quotes USING btree (security_id, message_id, quote_id);
CREATE INDEX ix_negotiation_msg_source_quotes ON :"ficc_schema".negotiation_messages USING gin (source_quote_ids);
CREATE INDEX ix_negotiation_refer_message ON :"ficc_schema".negotiation_quote_operations USING btree (message_id, created_at DESC);
CREATE INDEX ix_negotiation_refer_quote ON :"ficc_schema".negotiation_quote_operations USING btree (quote_id, created_at DESC);
CREATE INDEX ix_negotiation_parse_recovery ON :"ficc_schema".negotiation_messages USING btree (parse_next_attempt_at, message_id) WHERE parse_status IN ('PENDING','FAILED');
CREATE INDEX ix_negotiation_send_recovery ON :"ficc_schema".negotiation_send_attempts USING btree (attempt_state, updated_at, attempt_key) WHERE attempt_state IN ('PENDING','DISPATCHING','AWAITING_RESULT','UNKNOWN');
CREATE INDEX ix_negotiation_receipt_match ON :"ficc_schema".negotiation_receipts USING btree (environment, venue, session_name, venue_business_date, venue_message_id, venue_operation_no);
CREATE INDEX ix_negotiation_receipt_recovery ON :"ficc_schema".negotiation_receipts USING btree (received_at, receipt_key) WHERE apply_state='PENDING';
CREATE INDEX ix_negotiation_event_recovery ON :"ficc_schema".negotiation_events USING btree (environment, owner_user_id, user_sequence) WHERE output_state='PENDING';
CREATE INDEX ix_negotiation_policy_owner ON :"ficc_schema".negotiation_policies USING btree (environment, owner_user_id, updated_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX ix_negotiation_crm_reverse ON :"ficc_schema".crm_venue_links USING btree (crm_org_id, crm_contact_id, environment, venue);
CREATE INDEX ix_negotiation_uplink_fk_01 ON :"ficc_schema".negotiation_messages (request_key, environment, owner_user_id);
CREATE INDEX ix_negotiation_uplink_fk_03 ON :"ficc_schema".negotiation_quote_operations (request_key, environment, owner_user_id);
CREATE INDEX ix_negotiation_uplink_fk_04 ON :"ficc_schema".negotiation_quote_operations (message_id, environment, owner_user_id);
CREATE INDEX ix_negotiation_uplink_fk_05 ON :"ficc_schema".negotiation_quote_operations (quote_id, message_id);
CREATE INDEX ix_negotiation_uplink_fk_06 ON :"ficc_schema".negotiation_quote_operations (reused_operation_key, quote_id);
CREATE INDEX ix_negotiation_uplink_fk_07 ON :"ficc_schema".negotiation_events (message_id, environment, owner_user_id);
CREATE INDEX ix_negotiation_uplink_fk_08 ON :"ficc_schema".negotiation_events (quote_id, message_id);
CREATE INDEX ix_negotiation_uplink_fk_09 ON :"ficc_schema".negotiation_send_attempts (message_id, environment, owner_user_id);
CREATE INDEX ix_negotiation_uplink_fk_10 ON :"ficc_schema".negotiation_send_attempts (request_key, environment, owner_user_id);
CREATE INDEX ix_negotiation_uplink_fk_11 ON :"ficc_schema".negotiation_send_targets (attempt_key, message_id, request_key, input_no, operation_type);
CREATE INDEX ix_negotiation_uplink_fk_12 ON :"ficc_schema".negotiation_send_targets (operation_key, quote_id, message_id, request_key, input_no);
CREATE INDEX ix_negotiation_uplink_fk_13 ON :"ficc_schema".negotiation_receipts (attempt_key, environment, venue, session_name);
CREATE INDEX ix_negotiation_uplink_fk_14 ON :"ficc_schema".negotiation_events (source_attempt_key, message_id);
CREATE INDEX ix_negotiation_uplink_fk_15 ON :"ficc_schema".negotiation_events (source_receipt_key, source_receipt_detail_no, source_attempt_key);
CREATE INDEX ix_negotiation_uplink_fk_17 ON :"ficc_schema".negotiation_policy_versions (policy_id, restored_from_version);
CREATE INDEX ix_negotiation_uplink_fk_18 ON :"ficc_schema".negotiation_policies (policy_id, current_version);

-- 仅评审目标结构；现有安装须另行准备迁移，不能作为自动启动脚本。

ALTER TABLE :"ficc_schema".negotiation_quotes ADD CONSTRAINT fk_negotiation_21
    FOREIGN KEY (latest_operation_key, quote_id) REFERENCES :"ficc_schema".negotiation_quote_operations (operation_key, quote_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE :"ficc_schema".negotiation_events ADD CONSTRAINT fk_negotiation_22
    FOREIGN KEY (source_operation_key, quote_id) REFERENCES :"ficc_schema".negotiation_quote_operations (operation_key, quote_id)
    ON UPDATE NO ACTION ON DELETE NO ACTION;
CREATE INDEX ix_negotiation_latest_operation ON :"ficc_schema".negotiation_quotes (latest_operation_key, quote_id);
CREATE INDEX ix_negotiation_source_operation ON :"ficc_schema".negotiation_events (source_operation_key, quote_id);
CREATE INDEX ix_negotiation_quote_state ON :"ficc_schema".negotiation_quotes (message_id, quote_state, quote_id);

COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.quote_state IS '报价唯一当前业务生命周期：PENDING_SEND、ACTIVE、SEND_FAILED、SEND_UNKNOWN、REFER_PENDING、REFER_UNKNOWN、REFERRED';

COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.revision IS '报价自身版本，初始1；状态、要素、错误或可操作性变化时递增，不复制父消息revision';

COMMENT ON COLUMN :"ficc_schema".negotiation_quotes.latest_operation_key IS '最近实际执行的QuoteOperation；无操作为空；复用请求不改此指针；用于恢复操作资格和追溯，不能重新推导并覆盖quote_state';

COMMENT ON COLUMN :"ficc_schema".negotiation_quote_operations.operation_type IS '首期仅REFER；命名为通用操作不代表已支持改价或成交';

COMMENT ON COLUMN :"ficc_schema".negotiation_events.entity_type IS 'MESSAGE或QUOTE；决定本事件更新哪个领域对象及哪个独立revision';

COMMENT ON COLUMN :"ficc_schema".negotiation_events.quote_revision IS 'QUOTE事件的报价版本；MESSAGE事件为空';

COMMENT ON COLUMN :"ficc_schema".negotiation_events.source_operation_key IS '触发本次报价变化的操作；创建或原发送联动无此操作时为空';

ROLLBACK;
