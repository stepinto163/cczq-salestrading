"""从评审SQL生成精简版目标表字典和ER图；不读取后覆盖部署DDL，不执行数据库操作。"""
from pathlib import Path
import importlib.util
import re
ASSETS=Path(__file__).resolve().parent
SOURCE=ASSETS.parent.parent/'QT上行报价询价回价-首期设计评审-20261226.md'
SQL=(ASSETS/'schema-review.sql').read_text(encoding='utf-8')
TABLES={}
for name,body in re.findall(r'CREATE TABLE :"ficc_schema"\.(\w+) \(\n(.*?)\n\);',SQL,re.S):
    columns=[]
    for line in body.splitlines():
        m=re.fullmatch(r'    (\w+) ([a-z]+(?:\[\])?(?:\(\d+(?:,\d+)?\))?)( NOT NULL)?,?',line)
        if m: columns.append((m[1],m[2],bool(m[3])))
    TABLES[name]={'columns':columns,'body':body}
COMMENTS={(t,c):v.replace("''", "'") for t,c,v in re.findall(r"COMMENT ON COLUMN :\"ficc_schema\"\.(\w+)\.(\w+) IS '((?:[^']|'')*)';",SQL)}
PURPOSES=dict(re.findall(r"COMMENT ON TABLE :\"ficc_schema\"\.(\w+) IS '([^']*)';",SQL))
PURPOSES['crm_venue_links'] = 'CRM与Venue关联表及只读加载已有。CRMSvr拟从外部CRM HTTP接口拉取首次/日终全量、交易中时间增量，未命中另行异步上报。源updatedAt、检查点、解除凭据和同步/上报存储待开发（见8.8—8.12）；以下仅列现有DDL，不宣称同步已实现'
FKS=re.findall(r'ALTER TABLE :"ficc_schema"\.(\w+) ADD CONSTRAINT (\w+)\s+FOREIGN KEY \(([^)]+)\) REFERENCES :"ficc_schema"\.(\w+) \(([^)]+)\)',SQL)

def generate_dictionary():
    intro="""## 9. 目标表结构与ER图

**本节与本轮运行时DDL一致。首次启动在事务内建表或迁移；Quote和QtIntake须配套升级。** 仍为13张表，不因对象更名增加表；业务字段展开为列，首次幂等应答保存在request.response。使用部署schema，不写死环境。目标报价表无refer_state，当前生命周期由quote_state唯一表达，历史执行状态在操作/尝试/回执中保存。

| 归属 | 表及领域职责 |
|---|---|
| QuoteSvr | negotiation_requests、negotiation_messages、negotiation_quotes、negotiation_quote_operations、negotiation_events |
| QtIntake | negotiation_send_attempts（真实发送尝试）、negotiation_send_targets（尝试覆盖目标）、negotiation_receipts（回执） |
| 策略 | negotiation_policies、negotiation_policy_versions、negotiation_policy_scopes、negotiation_policy_template_parts |
| CRM关联 | crm_venue_links；账号互转仍使用已有qt_user_directory |

![业务对象ER图](assets/qt-unified-send/er-business.svg)

**成功受理的发送请求（SEND）与Message为1对1..N；成功受理的Refer请求与目标QuoteOperation为1对1..N，不新建报价Message。两种请求共用请求表，但按请求类型分别约束；无有效收件人或无目标的请求应校验失败，不能用零条子记录表达成功受理。**

Message与Quote为1对0..N；纯文本或尚未解析时允许没有Quote。Quote不能跨Message引用或重挂。source_quote_ids指向已有站内quotes/历史报价，为逻辑关联，无数组元素外键。旧表和旧ID列名的映射集中见第10节。

![发送尝试及回执ER图](assets/qt-unified-send/er-venue.svg)

Refer受理先插QuoteOperation，再更新Quote.latest_operation_key与quote_state/revision，同事务提交；创建Quote时latest_operation_key为空。因此虽有双向关联，不需要延迟外键。复用请求引用同一Quote的实际操作，不形成复用链，不替换latest_operation_key。FK不做级联删除，清理需先核对未完成/引用关系。

![策略及CRM关联ER图](assets/qt-unified-send/er-policy.svg)

实线是物理外键；虚线表示逻辑引用或可选关联，以字段字典为准。策略仍保留版本历史、逻辑删除和回滚新版本；current_version由事务维护，不加反向延迟外键。CRM外部对象不绑定物理删除生命周期。

### 独立版本与事件约束

negotiation_events用entity_type区分MESSAGE/QUOTE。MESSAGE事件只填message_revision；QUOTE事件只填quote_id和quote_revision，message_id仅用于关联，不写父版本。两类分别有对象＋版本＋change_no唯一约束，不能再使用父版本统管报价变化。ACK驱动事件关联实际attempt/receipt，Refer事件再关联operation；本地受理/解析无ACK来源时保持空。

内部user_sequence用于可靠输出恢复；外部sequence属于每个stream，两者不能混用。中间阶段SUPPRESSED仍可审计，不单独触发推送；报价业务状态、错误及可操作性变化不得被抑制。对象状态/版本/事件与输出意图同事务提交，实际网络推送由异步流程执行。

### 逐表字段

必填对应NOT NULL；独立版本、CHECK、FK及索引见本节评审SQL。以下列名是目标存储，不是自动新增的客户端入参。

"""
    chunks=[intro]
    for number,(name,table) in enumerate(TABLES.items(),1):
        chunks += [f'#### {number}. {name}\n',PURPOSES[name]+'。\n','| 列 | 类型 | 必填 | 含义 |','|---|---|---|---|']
        for col,kind,required in table['columns']:
            chunks.append(f'| {col} | {kind} | {"是" if required else "否"} | {COMMENTS[(name,col)]} |')
        keys=re.findall(r'(?:PRIMARY KEY|UNIQUE) \([^)]+\)',table['body'])
        chunks += ['\n主键/唯一约束：'+'；'.join(keys)+'。\n']
        related=[f'{columns} → {parent}({pcols})' for child,_,columns,parent,pcols in FKS if child==name]
        if related: chunks += ['外键：'+'；'.join(related)+'。\n']
    chunks += ['### 存储及迁移边界\n\n请求首次应答持久提交才返回ACCEPTED；新数据写目标quote_state并维护各自revision，恢复不再用旧refer_state实时推导。旧数据只在显式迁移时按已有事实回填，不能将旧恢复算法一直作为第二套状态来源。所有操作错误和ACK保留。\n\n[目标结构评审SQL](assets/qt-unified-send/schema-review.sql)包含列、约束、索引与注释；仅评审，不是可直接运行的升级脚本。运行时由Common初始化器在事务内改名、回填并校验，失败回滚；隔离PostgreSQL已验，目标TBase尚未实测。\n\n']
    text=SOURCE.read_text(encoding='utf-8')
    start=text.index('\n## 9. 目标表结构与ER图')+1
    end=text.index('\n## 10. 数据迁移与验收边界')+1
    SOURCE.write_text(text[:start]+'\n'.join(chunks)+text[end:],encoding='utf-8')

def diagrams():
    spec=importlib.util.spec_from_file_location('schema_diagram',ASSETS.parent/'venue-inquiry-draft01/build_review.py')
    base=importlib.util.module_from_spec(spec); spec.loader.exec_module(base); base.ASSETS=ASSETS
    d=base.Diagram(1880,1010,'ER 1 · NegotiationMessage / Quote / Operation','成功受理：SEND请求至少生成一条Message；REFER请求至少对应一条QuoteOperation。')
    def box(x,y,title,lines): d.box(x,y,540,155,title,lines,title_size=17)
    box(30,130,'negotiation_requests · 请求记录',['PK request_key','用户＋request_id唯一；类型SEND / REFER','请求状态 / 首次response，不再设结果表'])
    box(660,130,'negotiation_messages · Message',['PK message_id / FK request_key（发送请求）','正文、收件人、source_quote_ids','发送状态 / 解析状态 / revision'])
    box(1290,130,'negotiation_quotes · Quote',['PK quote_id / FK message_id / revision','券、方向、价、量、清算','quote_state；latest_operation_key → 操作'])
    box(660,500,'negotiation_quote_operations',['PK operation_key / FK request、message、quote','每个目标一行，共用request_key/input_no','选择范围、期限、逐笔结果、复用关联'])
    box(1290,500,'negotiation_events · 状态留痕',['PK event_key / FK message、quote','entity_type / 各自revision / 状态变化','操作、发送尝试和ACK来源关联'])
    d.box(30,500,540,155,'站内报价 / 历史报价（已有）',['source_quote_ids逻辑关联','不单建来源表','不依赖日切后原对象仍在当前表'],color='#758398',dashed=True,title_size=17)
    d.arrow([(570,205),(660,205)],'1 → 1..N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → 0..N',(1212,169))
    d.arrow([(300,285),(300,390),(780,390),(780,500)],'REFER请求 1 → 1..N 操作',(340,358))
    d.arrow([(930,285),(930,500)],'消息1 → N',(948,420))
    d.arrow([(1560,285),(1560,365),(1110,365),(1110,500)],'Quote 1 → 0..N 操作',(1220,330))
    d.arrow([(1200,250),(1245,250),(1245,570),(1290,570)],'消息1 → N事件',(1280,440))
    d.arrow([(700,285),(620,285),(620,460),(300,460),(300,500)],'source_quote_ids',(352,430),dashed=True,color='#758398')
    d.text(32,780,'原发送ACK可联动Message及Quote；单笔Refer只推进该Quote版本，父Message不变。',20)
    d.text(32,825,'消息及Quote不重复正文；撤价共用字段允许少量重复，不再为此建请求头。',20)
    d.arrow([(1520,285),(1520,440),(1070,440),(1070,500)],'最近操作 0..1',(1190,410),dashed=True)
    d.save('er-business')
    d=base.Diagram(1880,1010,'ER 2 · 发送记录与渠道回执','QtIntake写发送和ACK，QuoteSvr写业务状态；后台异步提交并传事件，不占实时处理线程。')
    box(30,130,'negotiation_messages / negotiation_requests',['消息与请求（已有业务父对象）','message_id / request_key','请求输入位置input_no固定'])
    box(660,130,'negotiation_send_attempts · 实际发送',['PK attempt_key / FK message、request','operation_type：SEND / REFER','实际正文、地址、18044、18217、状态'])
    box(1290,130,'negotiation_receipts · 渠道回执',['PK receipt_key＋detail_no','FK attempt_key可空，未知也保存','ACK公共值＋逐笔结果；原文只存首行'])
    box(30,540,'negotiation_quote_operations',['每个目标一行，固定quoteId','首期每笔各发一条ref文字','未知结果不自动重发'])
    box(660,540,'negotiation_send_targets · 实际覆盖目标',['PK attempt_key＋quote_id','复合FK绑定同请求、输入、消息、目标','首期逐笔发送，每次绑定一个操作目标'])
    box(1290,540,'negotiation_events · 变化依据',['FK source_attempt_key / source_operation_key','FK source_receipt_key＋detail_no','ACK驱动变化必须关联，不伪填无来源事件'])
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(930,285),(930,540)],'1 → N（REFER）',(950,391))
    d.arrow([(570,615),(660,615)],'1 → N',(582,578))
    d.arrow([(1560,285),(1560,540)],'来源ACK关联',(1580,391))
    d.text(32,825,'没有循环组的ACK也存一行；一条ACK所有行原子保存，完整原文只存一次。',20)
    d.text(32,870,'首次应答不被ACK覆盖；发送成功不等于成交，也不等于原生撤价成功。',20)
    d.save('er-venue')
    d=base.Diagram(1880,1000,'ER 3 · 策略配置与CRM关联','策略参数展开为不可变版本及明细；发消息不依赖策略的当前版本，不把配置与运行状态混在一起。')
    box(30,130,'negotiation_policies · 策略',['PK policy_id','owner / current_version / revision','逻辑删除，不删历史'])
    box(660,130,'negotiation_policy_versions · 版本',['PK policy_id＋version / FK policy_id','name、enabled、effective_time','回滚生成新版本；保留来源版本'])
    box(1290,130,'negotiation_policy_template_parts',['PK policy_id＋version＋part_no','FK策略版本','FIELD字段名 / TEXT固定文字'])
    box(660,505,'negotiation_policy_scopes · 范围',['PK policy_id＋version＋condition_no','FK策略版本；一行一个明确维度值','券、债类、人员、机构、市场、方向分列'])
    box(30,505,'crm_venue_links · 身份关联',['PK link_key','环境＋Venue＋地址类型＋地址','CRM机构/人员、状态、证据及有效期'])
    d.box(1290,505,540,155,'已有目录 / CRM / 站内报价',['qt_user_directory继续做QT账号互转','CRM、source_quote_ids是逻辑引用','不绑定外部删除生命周期'],color='#758398',dashed=True,title_size=17)
    d.arrow([(570,205),(660,205)],'1 → N',(582,169))
    d.arrow([(1200,205),(1290,205)],'1 → N',(1212,169))
    d.arrow([(930,285),(930,505)],'1 → N',(946,372))
    d.arrow([(700,130),(700,105),(300,105),(300,130)],'current_version逻辑引用，同事务维护',(308,83),dashed=True,color='#758398')
    d.arrow([(300,660),(300,750),(1550,750),(1550,660)],'逻辑关联，不建立外部物理FK',(690,718),dashed=True,color='#758398')
    d.text(32,885,'模板/范围变化不回写已发送文本。sendDefaults当前只接受空对象；有效期随发送请求传入。',18)
    d.save('er-policy')

assert len(TABLES)==13 and len(FKS)==21
assert set(COMMENTS)=={(name,col) for name,t in TABLES.items() for col,_,_ in t['columns']}
for child,_,cols,parent,pcols in FKS:
    assert child in TABLES and parent in TABLES
    assert len(cols.split(','))==len(pcols.split(','))
    assert set(x.strip() for x in cols.split(',')) <= {x[0] for x in TABLES[child]['columns']}
    assert set(x.strip() for x in pcols.split(',')) <= {x[0] for x in TABLES[parent]['columns']}
assert 'refer_state' not in TABLES['negotiation_quotes']['body']
assert all(x in TABLES['negotiation_quotes']['body'] for x in ('quote_state','revision','latest_operation_key'))
generate_dictionary()
diagrams()
print(f'目标评审结构：{len(TABLES)}表、{len(COMMENTS)}列、{len(FKS)}外键；未执行DDL。')
