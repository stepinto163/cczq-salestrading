"""从运行时DDL生成现有精简版字典和ER图，不执行数据库操作。"""
from pathlib import Path
import importlib.util
import re

ASSETS = Path(__file__).resolve().parent
SOURCE = ASSETS.parent.parent / 'QT上行报价询价回价-首期设计评审-20261226.md'
ROOT = ASSETS.parents[3]
RUNTIME = ROOT / 'iteration1/cgws-ficc-saletrading-common/src/main/resources/quote-send-schema.sql'
SQL = RUNTIME.read_text(encoding='utf-8')
TABLES = {}
for name, body in re.findall(r'CREATE TABLE :"ficc_schema"\.(\w+) \(\n(.*?)\n\);', SQL, re.S):
    columns = []
    for line in body.splitlines():
        match = re.fullmatch(r'    (\w+) ([a-z]+(?:\[\])?(?:\(\d+(?:,\d+)?\))?)( NOT NULL)?,?', line)
        if match:
            columns.append((match[1], match[2], bool(match[3])))
    TABLES[name] = {'columns': columns, 'body': body}
COMMENTS = {(table, column): comment.replace("''", "'") for table, column, comment in re.findall(
    r'''COMMENT ON COLUMN :"ficc_schema"\.(\w+)\.(\w+) IS '((?:[^']|'')*)';''', SQL)}
PURPOSES = dict(re.findall(r'''COMMENT ON TABLE :"ficc_schema"\.(\w+) IS '([^']*)';''', SQL))
FKS = re.findall(r'ALTER TABLE :"ficc_schema"\.(\w+) ADD CONSTRAINT (\w+)\s+FOREIGN KEY \(([^)]+)\) REFERENCES :"ficc_schema"\.(\w+) \(([^)]+)\)', SQL)
OVERRIDES = {
    ('quote_send_messages', 'valid_until_time'): '实际发送截止时间；客户端省略时为首次受理加30分钟，重试不延长',
    ('quote_send_messages', 'parse_business_date'): '首次受理的业务日期；跨日PENDING恢复转FAILED，当前不支持历史日重新解析',
    ('quote_send_messages', 'parse_next_attempt_at'): '预留恢复调度字段；当前不据此自动重试FAILED解析',
    ('quote_send_messages', 'recipient_credit_code'): '预留对手统一信用代码；当前受理写入未填',
    ('quote_send_messages', 'recipient_crm_org_id'): '预留对手CRM机构ID；当前受理写入未填',
    ('quote_send_messages', 'recipient_crm_contact_id'): '预留对手CRM人员ID；当前受理写入未填',
    ('quote_send_events', 'quota_id'): 'Refer事件填写目标quotaId；原发送/解析事件为空',
    ('quote_send_events', 'source_attempt_key'): '预留实际发送关联；当前appendEvent未填',
    ('quote_send_events', 'source_receipt_key'): '预留回执关联；当前appendEvent未填',
    ('quote_send_events', 'source_receipt_detail_no'): '预留回执明细行号；当前appendEvent未填',
    ('quote_send_messages', 'send_error_code'): '预留错误码；当前状态更新只写send_error_message',
    ('quote_send_messages', 'venue_error_code'): '预留渠道错误码；当前未填，原始结果查发送/回执表',
    ('quote_send_messages', 'parse_error_code'): '预留解析错误码；当前只写parse_error_message',
    ('quote_send_details', 'refer_state'): '撤价执行事实及旧referState兼容值，初始NONE；逐笔业务状态为quoteState，恢复时由已提交事实还原',
    ('quote_send_details', 'refer_error_code'): '预留撤价错误码；当前只写refer_error_message',
    ('quote_send_details', 'refer_venue_error_code'): '预留撤价渠道错误码；当前未填',
    ('quote_send_refers', 'venue_error_code'): '预留渠道错误码；当前未填',
    ('quote_send_events', 'previous_state'): 'Refer事件填写变化前referState；原发送/解析事件暂未填',
    ('quote_send_events', 'venue_error_code'): '预留渠道错误码；当前appendEvent未填',
    ('quote_send_receipts', 'venue_quote_id'): '预留外部报价ID；当前TEXT回执保存路径未填',
}
COMMENTS.update(OVERRIDES)

def generate_sql():
    # 保留运行时全部DDL，只校正文档中的中文说明；BEGIN/ROLLBACK仅用于提醒评审用途。
    review = SQL
    for (table, column), comment in OVERRIDES.items():
        pattern = r"COMMENT ON COLUMN :\"ficc_schema\"\." + table + r"\." + column + r" IS '[^']*';"
        replacement = 'COMMENT ON COLUMN :"ficc_schema".' + table + '.' + column + " IS '" + comment.replace("'", "''") + "';"
        review, count = re.subn(pattern, lambda _: replacement, review)
        assert count == 1, (table, column)
    (ASSETS / 'schema-review.sql').write_text(
        '-- V1.10.77实际结构镜像，仅供评审；不要代替部署迁移。\nBEGIN;\n' + review + '\nROLLBACK;\n', encoding='utf-8')

def generate_dictionary():
    intro = '''## 9. 关系表设计与ER图

运行时共13张表、19个物理外键，使用部署db.schema，不写死环境。业务字段展开为列；仅request.response使用JSONB保存首次协议应答，source_quote_ids用TEXT数组保存可选来源。本文字典由实际quote-send-schema.sql生成，标明“预留”的列不等于已具备相应功能。

| 归属 | 表及用途 |
|---|---|
| QuoteSvr业务 | quote_send_requests（请求及首次结果）、messages（正文×收件人）、details（quotaId明细）、refers（逐笔撤价）、events（状态变化）；均带quote_send_前缀 |
| QtIntake执行 | quote_send_records（实际发送）、targets（撤价目标关联）、receipts（原始ACK与逐明细结果） |
| QuoteSvr策略 | quote_send_policies、policy_versions、policy_scopes、policy_template_parts，后3张亦带quote_send_前缀 |
| CRM目录 | crm_venue_links；账号互转继续复用已有qt_user_directory，不另复制目录 |

![业务台账ER图](assets/qt-unified-send/er-business.svg)

站内quotes与外发details是不同业务对象。source_quote_ids指向原站内报价，是逻辑关联、不建数组元素FK。messageId分组、quotaId分行。请求结果直接保存在请求表，不另设结果表。

![实际发送及回执ER图](assets/qt-unified-send/er-venue.svg)

当前每笔Refer各发一条文字，targets绑定本次实际目标。回执公共字段允许重复，完整FIX只存第1行；未能关联的ACK也保存。events的source_attempt_key/source_receipt_key等FK列目前没有填充，不能据此宣称事件到ACK已经全链路关联。

![策略及CRM关联ER图](assets/qt-unified-send/er-policy.svg)

策略版本不可变、删除为逻辑删除、回滚生成新版本。为兼容TBase分片表，不建current_version反向外键；策略和配置版本在同一事务保存，修改按策略行锁及revision校验。已有原生PG额外反向外键不在启动时主动删除。CRM及来源报价采用逻辑引用，不绑定外部表的删除生命周期。实线为物理FK，虚线为逻辑关系；预留关系单独标注。

### 逐表字段

以下必填对应NOT NULL；复合唯一键、CHECK和索引原文见本节SQL链接。列说明是存储用途，不是新增前端入参。

'''
    chunks = [intro]
    for number, (name, table) in enumerate(TABLES.items(), 1):
        chunks += [f'#### {number}. {name}\n', PURPOSES[name] + '。\n', '| 列 | 类型 | 必填 | 实际含义 |', '|---|---|---|---|']
        for column, kind, required in table['columns']:
            chunks.append(f'| {column} | {kind} | {"是" if required else "否"} | {COMMENTS[(name, column)]} |')
        keys = re.findall(r'(?:PRIMARY KEY|UNIQUE) \([^)]+\)', table['body'])
        chunks += ['\n主键/唯一约束：' + '；'.join(keys) + '。\n']
        related = [f'{columns} → {parent}({parent_columns})' for child, _, columns, parent, parent_columns in FKS if child == name]
        if related:
            chunks += ['外键：' + '；'.join(related) + '。\n']
    chunks += ['''### 存储与恢复边界

后台事务提交请求、消息及首次response后才返回ACCEPTED；同用户/环境/requestId重试返回原结果，后续状态另查。消息及明细状态与事件同事务更新；提交完成后通知内存View。QuoteSvr和QtIntake当前通过内部命令/回调协作，并以共享数据库后台恢复，不能描述成已经脱离数据库的纯事件总线。

用户事件序号通过后台PG事务级用户锁分配；消息按行锁合并，不是全局业务锁。未知发送不自动重发；Refer的重复目标复用原执行记录。历史保留与自动归档尚未实施，不能按日删除未完成或被引用记录。

全新库由启动组件创建结构；已有结构会核验表、字段和约束，不是任意旧结构自动迁移。部署仍需按实际基线检查。恢复索引中包含FAILED不代表代码已经实现失败解析自动重试。

[SQL结构镜像：与运行时DDL对齐，含列说明、约束及索引](assets/qt-unified-send/schema-review.sql)。此轮没有连接数据库或执行DDL。

''']
    content = SOURCE.read_text(encoding='utf-8')
    start = content.index('## 9. 关系表设计与ER图')
    end = content.index('## 10. 已验证范围与未完成项')
    SOURCE.write_text(content[:start] + '\n'.join(chunks) + content[end:], encoding='utf-8')

def diagrams():
    spec=importlib.util.spec_from_file_location('schema_diagram',ASSETS.parent/'venue-inquiry-draft01/build_review.py')
    base=importlib.util.module_from_spec(spec); spec.loader.exec_module(base); base.ASSETS=ASSETS
    d=base.Diagram(1880,1010,'ER 1 · 报价消息与撤价','请求内保存首次应答；来源ID放消息数组；撤价每个目标一行。实线FK，虚线逻辑引用。')
    def box(x,y,title,lines): d.box(x,y,540,155,title,lines,title_size=19)
    box(30,130,'quote_send_requests · 请求记录',['PK request_key','用户＋request_id唯一','请求状态 / 首次response，不再设结果表'])
    box(660,130,'quote_send_messages · 报价消息',['PK message_id / FK request_key','正文、收件人、source_quote_ids','发送状态 / 解析状态 / revision'])
    box(1290,130,'quote_send_details · 报价明细',['PK quota_id / FK message_id','券、方向、价、量、清算','逐笔Refer当前状态'])
    box(660,500,'quote_send_refers · 撤价记录',['PK refer_key / FK request、message、quota','每个目标一行，共用request_key/input_no','选择范围、期限、逐笔结果、复用关联'])
    box(1290,500,'quote_send_events · 状态留痕',['PK event_key / FK message、quota','每用户流水 / 父版本 / 状态变化','source_*溯源列目前预留，尚未填写'])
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
    box(30,540,'quote_send_refers · 撤价记录',['每个目标一行，固定quotaId','当前每笔各发一条ref文字','未知结果不自动重发'])
    box(660,540,'quote_send_targets · 实际覆盖目标',['PK attempt_key＋quota_id','复合FK绑定同请求、输入、消息、目标','当前逐笔发送，每次绑定一个目标'])
    box(1290,540,'quote_send_events · 变化依据',['预留FK source_attempt_key','预留FK source_receipt_key＋detail_no','上述溯源列当前未填，不保证完整关联'])
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(930,285),(930,540)],'1 → N（REFER）',(950,391))
    d.arrow([(570,615),(660,615)],'1 → N',(582,578))
    d.arrow([(1560,285),(1560,540)],'预留关联',(1580,391))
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
    d.arrow([(700,130),(700,105),(300,105),(300,130)],'current_version逻辑引用，同事务维护',(308,83),dashed=True,color='#758398')
    d.arrow([(300,660),(300,750),(1550,750),(1550,660)],'逻辑关联，不建立外部物理FK',(690,718),dashed=True,color='#758398')
    d.text(32,885,'模板/范围变化不回写已发送文本。sendDefaults当前只接受空对象；有效期随发送请求传入。',18)
    d.save('er-policy')


assert len(TABLES) == 13 and len(FKS) == 19
assert all(table['columns'] for table in TABLES.values())
assert sum(len(table['columns']) for table in TABLES.values()) == len(COMMENTS)
generate_sql()
generate_dictionary()
diagrams()
print(f'运行时结构：{len(TABLES)}表、{len(COMMENTS)}列、{len(FKS)}外键；仅文档生成，未执行DDL。')
