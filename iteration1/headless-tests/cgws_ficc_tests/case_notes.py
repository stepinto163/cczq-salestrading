"""每个业务用例的中文注释：目的、输入、预期和前提，与执行清单共同输出。

参数化用例逐个展开页面、字段和操作符，不把219个用例隐藏在一句“筛选测试”中。
这里描述断言，不根据被测接口的实际返回反推期望。
"""

PAGE_NAMES = {
    "today": "今日报价", "history": "历史报价", "creditAll": "信用全部",
    "creditBest": "信用最优", "rateAll": "利率全部", "rateBest": "利率最优",
}
OPERATOR_NOTES = {
    "EQ": ("样本属性排序后的中间值", "只命中等于指定值的样本；集合属性包含该值即命中"),
    "IN": ("样本属性的最小值与最大值组成列表", "命中列表中任一值，同列表内按OR处理"),
    "GT": ("样本属性的中间值作为下界", "只命中严格大于下界的值，不含边界"),
    "GTE": ("样本属性的中间值作为下界", "命中大于或等于下界的值，包含边界"),
    "LT": ("样本属性的中间值作为上界", "只命中严格小于上界的值，不含边界"),
    "LTE": ("样本属性的中间值作为上界", "命中小于或等于上界的值，包含边界"),
    "BETWEEN": ("[中间值, 中间值]闭区间", "命中边界值，排除区间外值；验证两端相等仍为有效闭区间"),
    "EXISTS": ("true", "只命中具有该属性的样本，缺失值排除"),
}


def note(purpose, inputs, expected, preconditions="真实服务可达，使用专用测试账户和DM真实样本"):
    """统一说明结构，供源码、--list-cases和报告使用。"""
    return {"purpose": purpose, "inputs": inputs, "expected": expected, "preconditions": preconditions}


# 以下每条分别说明测试目的、输入、预期；参数化分支见describe_case。
BUSINESS_NOTES = {
    "environment.ready": note("确认真实登录及数据准备成功", "GW地址、trader账户、DM/FICC只读连接、样本预算；写入模式另用observer", "登录成功，DM与Base至少2只交集；写入前两个账户在样本券上均无有效或待确认报价"),
    "crm.query": note("核对CRM列表与按ID读取一致", "机构列表前10条中的首条真实机构ID", "Base按ID获取结果包含该机构；无真实机构则阻塞"),
    "dictionary.contract": note("核对近期筛选字段协议已部署", "ficc.quote.dictionary.query空请求", "非空字段目录包含remainingYears、issueYear、geographyCode、ncdType、ratingOutlook、municipalLevel"),
    "recommendation.contract": note("验证推荐读取协议，不验证推荐排序算法", "首只样本券、最近7天日期范围", "返回相同券与日期范围、recommendations列表及scoringVersion；空推荐列表允许"),
    "notification.readiness": note("验证提醒偏好和视图可读取", "读取偏好、订阅提醒、打开ALL视图后关闭", "四个开关均为布尔值，视图totalCount为整数"),
    "validation.error": note("验证非法条件被拒绝且用户提示不泄漏内部报价编号", "未知筛选字段，以及随机不存在的报价ID", "非法字段返回1001和中文提示；不存在的报价失败，Msg不包含所提交的内部ID"),
    "parser.configured": note("验证真实解析器的方向、价格、报量及干扰数字处理", "parserCases黄金样本；默认包含Bid/Ofr单边、2.50/2.51与1000/2000双边、票面3.48和估值2.40干扰、剩余期限16.37与1.925 ofr 10000", "每条文本返回精确的预期条数和各字段；双边价量各自对应，期限/票面/估值不能替代报价；配置的日期字段同样逐项比较", "当前实际Parser服务可用；节假日日期必须另配独立日历预期，不默认宣称覆盖"),
    "fixtures.create": note("建立有限的正反例报价集合", "最多10只真实DM样本，交替Bid/Ofr，报量1..N，价格2.50起每只加0.01并交替标签", "创建响应完整保留价格和标签，至少两条；通过API登记清理，不写DM"),
    "quote.lifecycle": note("验证单笔报价完整生命周期和版本控制", "草稿→确认→数量7/紧急修改→旧版本再改→Refer→Unrefer", "草稿不入历史；确认ACTIVE；旧版本返回1004；撤销REFERRED；还原产生新ACTIVE编号；异步落库后原报价历史仅一行"),
    "history.date-range": note("核对历史日期边界和最终记录唯一性", "本次样本当日历史，以及不含当日的日期范围", "当日原报价只保留一条最终记录；不含当日范围不返回本次报价"),
    "market.live": note("核对已打开视图收到报价撤销及恢复推送", "打开原视图，在视图存续期间Refer及Unrefer测试报价", "收到原报价移除及恢复新增事件；超时失败，不以重新查询代替推送"),
    "groups.shared": note("验证报价分组被提醒服务按同一ID引用", "创建关注分组及筛选分组，提醒配置引用其ID，再删除分组", "Quote查询包含保存的分组ID，Notification接受共享ID；本次分组进入清理清单"),
    "permissions.cross-user": note("验证跨用户修改禁止及MINE隔离", "observer尝试修改trader报价，并用MINE查询同券", "修改返回1003且版本不变；observer的MINE结果不含trader报价", "两个不同且有效的专用测试账户"),
    "notification.triggers": note("验证对价提醒、来源快照、已读与关闭行为", "observer创建反方向报价；trader切换四类提醒开关、对价提醒已读/未读", "出现COUNTER_QUOTE及对应快照；已读状态切换正确；全关后不保留本轮提醒；结束恢复原偏好", "两个账户和真实Notification链路；仅对价做触发验证，其他开关仅验证保存"),
    "filters.combinations": note("验证组合条件逻辑", "方向+数量、IN列表、同字段两个EQ、无命中条件及清空条件", "跨字段AND，同字段多值OR，空结果和清空过滤符合独立预期集合"),
    "quote.retry": note("验证同requestId重复修改的幂等性", "同一修改请求将数量设17，使用相同requestId发送两次", "两次results完全一致，重复调用不增加revision"),
    "quote.unrefer-once": note("验证每条原报价仅恢复一次且恢复参与六要素去重", "同owner/方向/券/清算速度/真实机构ID/联系人ID：A先Refer，再建B，Unrefer A", "恢复产生新报价，B变REFERRED；再次Unrefer A返回1005", "必须配置有效testCounterparty两个ID；缺少则写入前BLOCKED，真实响应六键须非空且一致"),
    "quote.pending-delete": note("防止未确认报价删除后污染正式历史", "创建PENDING_CONFIRM后调用delete并等待持久化", "数据库状态DELETED，正式每日历史无此报价；不声称覆盖跨日日终"),
    "geography.mixed": note("验证省与异省区县混选", "geographyCode IN [某省代码, 另一省某区县代码]，分别查询今日与历史", "匹配该省全部样本或指定区县样本，二者OR", "真实样本包含某省及另一省区县，否则BLOCKED"),
    "municipal.other": note("验证城投其他不能命中非城投", "今日/历史municipalLevel EQ Other", "只命中isMunicipal=true且层级Other的样本", "必须同时有Other层级的城投与非城投正反例"),
}


def describe_case(identifier):
    """按用例ID展开明确说明；新增用例未写说明时立即报错。"""
    if identifier in BUSINESS_NOTES:
        return dict(BUSINESS_NOTES[identifier])
    parts = identifier.split(".")
    if parts[0] == "filter":
        _, page, field, _, operator = parts
        operand, expectation = OPERATOR_NOTES[operator]
        return note(
            f"验证{PAGE_NAMES[page]}的{field} {operator}筛选",
            f"真实DM与本轮报价组成样本；{field} {operator}，操作数={operand}；同时限定本轮样本券",
            expectation + "。以独立DM映射/创建报价计算命中集；最优页比较券集合，其他页比较报价集合，不得多出或漏掉；municipalLevel=Other另限定城投",
            "运行字典声明该字段和操作符，样本同页至少有一个正例及一个反例；不满足则BLOCKED，不能把全命中或全空算通过",
        )
    if parts[0] == "reference":
        kind, slot = parts[1], parts[2]
        expected = {
            "identity": "securityId等于DM券码，market按DM类别区分RATE/CREDIT/NCD",
            "option": "DM embedded_option=0时hasExerciseOption为true；1/2/缺失为false",
            "maturity": "Base maturityDate与DM maturity_date日期一致；DM缺失则BLOCKED",
            "custom": "字段与配置的独立SQL expected列一致；decimal按配置容差；缺失语义一致，SQL不可返回多行",
        }[kind]
        return note(f"核对基础资料{kind}，样本/字段{slot}", f"样本{slot}的真实DM资料及ficc.base.get返回；custom使用referenceComparisons配置", expected)
    if parts[0] == "page":
        page = parts[1]
        return note(f"核对{PAGE_NAMES[page]}集合及分页", "仅本轮样本券，pageSize=2，逐页读取", "非最优页报价无重漏且按时间倒序；最优页包含预期券；信用页包括NCD，利率页仅RATE")
    if parts[0] == "search":
        _, page, field = parts
        inputs = {"bondSearchText": "首只样本券的代码主体", "institutionName": "首条报价的真实机构名称", "ownerSearchText": "trader登录用户名"}[field]
        return note(f"核对{PAGE_NAMES[page]}独立搜索{field}", f"securityId EQ首券 AND {field} CONTAINS {inputs}；再换成随机不存在字符串", "正例只返回本轮同券匹配报价；随机负例在本轮集合中为空；保留条件及期望/实际集合到证据", "样本报价已创建；机构搜索需真实CRM匹配名称，不能用原始未匹配文本代替")
    if identifier.startswith("market.original."):
        kind = parts[-1]
        label, price, price_type = {"1": ("收益率", "2.5000", "3"), "2": ("净价", "101.3330", "1"), "3": ("全价", "103.8934", "2")}[kind]
        return note(f"核对{label}报价原价展示与收益率并列档位", f"两个用户创建同券同方向、quoteType={kind}、price={price}、settlType=1；净价/全价不传yieldType", f"MDEntryPx={price}，PriceType={price_type}；两条收益率一致、MDPriceLevel相同且为正；没有comparableYield字段", "两个不同用户、真实计算服务，期限内返回两条完整行情；结束撤销这两条报价")
    raise ValueError("用例缺少目的/输入/预期注释：" + identifier)
