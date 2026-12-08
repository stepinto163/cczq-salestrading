# QtIntake接收报文字段说明

表名：`qt_received_messages`，位于服务配置 `db.schema` 指定的FICC数据库schema。

每行记录一次FIX应用报文接收，双边报价保存在同一行；不代表报价已确认或已转发成功。业务字段保存QT原值，缺失为NULL，价格类型、清算速度不转换为FICC枚举，报量不换算单位。

| 字段名 | 数据类型 | 说明 |
|---|---|---|
| `record_id` | bigserial（主键） | 数据库记录号，不是报价ID或全局提交水位 |
| `receive_id` | uuid（唯一） | 一次接收编号，后台重试不变，QT重发另记一次 |
| `instance_id` | uuid | 进程启动实例编号 |
| `receive_sequence` | bigint | 本实例接收入队顺序，丢记录可能有间断 |
| `received_at` | timestamptz | QtIntake收到报文的时间 |
| `stored_at` | timestamptz | 报文入库时间，不代表报价生效时间 |
| `session_id` | text | FIX会话 |
| `msg_type` | text | 原35报文类型 |
| `fix_sequence` | text | 原34会话序号 |
| `poss_dup_flag` | text | 原43重复发送标记 |
| `receiver_qt_account` | text | 原18004接收QT账号 |
| `receiver_user_id` | text | 接收时STC用户ID，不是路由后归属人 |
| `receiver_username` | text | 接收时STC登录名 |
| `receiver_name` | text | 接收时STC显示名 |
| `receiver_mapping` | text | 接收时QT账号与STC用户的匹配状态 |
| `external_quote_id` | text | 原117意向编号，可为占位值，不是FICC报价ID |
| `negotiation_id` | text | 原18033协商编号 |
| `group_number` | text | 原18136群号 |
| `group_id` | text | 原18474群标识 |
| `institution_name` | text | 原18036机构名称 |
| `institution_alt_name` | text | 原18037机构备用名称 |
| `contact_name` | text | 原18006对手联系人名称 |
| `sender_name` | text | 原18003发送人名称 |
| `security_code` | text | 原48券码，不补市场 |
| `security_name` | text | 原55券名 |
| `market_code` | text | 原100市场代码 |
| `side` | text | 原54方向，双边y原样保留 |
| `trans_type` | text | 原18045操作类型，含撤销Z |
| `source_time` | text | QT业务时间原文（FIX 60） |
| `quote_text` | text | 原18026报价原文 |
| `bid_price` | text | 原132买价，保留字符串精度及原值 |
| `offer_price` | text | 原133卖价，保留字符串精度及原值 |
| `bid_quantity` | text | 原134买量，不换算万元，零值原样保留 |
| `offer_quantity` | text | 原135卖量，不换算万元，零值原样保留 |
| `bid_price_type` | text | 原18042买价类型，不映射FICC枚举 |
| `offer_price_type` | text | 原18043卖价类型，不映射FICC枚举 |
| `settlement_type` | text | 原63通用清算速度，包含6原样保留 |
| `settlement_date` | text | 原64明确清算日期 |
| `trade_date` | text | 原75通用交易日期 |
| `bid_trade_date` | text | 原18166买方交易日 |
| `bid_settlement_type` | text | 原18167买方清算速度，不以通用值覆盖 |
| `offer_trade_date` | text | 原18168卖方交易日 |
| `offer_settlement_type` | text | 原18169卖方清算速度，不以通用值覆盖 |
| `operator_type` | text | 原18035操作人类型 |
| `chat_type` | text | 原18039聊天类型 |
| `counterparty_id` | text | 原18058对手标识 |
| `fix_fields` | jsonb | 完整FIX字段及重复组（含未展开为列的字段） |
| `raw_fix` | text | 完整FIX报文原文，字段之间使用SOH分隔符 |
