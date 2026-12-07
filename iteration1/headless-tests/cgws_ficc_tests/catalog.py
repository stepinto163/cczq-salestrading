"""固定典型场景清单；用例不随数据库行数和字典枚举数膨胀。"""
from .case_notes import describe_case

PAGES = ("today", "history", "creditAll", "creditBest", "rateAll", "rateBest")
FIELDS = (
    "productType", "bondSubtype", "ncdType", "hasExerciseOption", "optionType",
    "liquidityGrade", "issuerRating", "bondRating", "issuerCbrRating", "bondCbrRating",
    "yyRating", "ratingOutlook", "region", "city", "district", "municipalLevel",
    "isMunicipal", "isPerpetual", "isSubordinated", "isTaxExempt", "isCrossMarket",
    "isMortgage", "listingStatus", "listedMarket", "issueMethod", "ownershipType",
    "guaranteeType", "issuerId", "issuerName", "guarantorName", "hotTags",
    "couponRate", "remainingYears", "issueYear", "liquidityScore",
    "side", "quoteType", "settlType", "quantity", "price", "urgent", "recommended",
)
NUMERIC = ("remainingYears", "issueYear", "quantity", "price")
CROSS_PAGE = ("productType", "ncdType", "hasExerciseOption", "liquidityGrade", "remainingYears")
BUSINESS = (
    ("fixtures.create", "测试报价安全创建"), ("quote.lifecycle", "确认/修改/冲突/Refer/Unrefer"),
    ("history.date-range", "历史日期与每日最终行"), ("market.live", "撤销/恢复实时推送"),
    ("groups.shared", "共享分组与提醒"), ("permissions.cross-user", "双账户权限隔离"),
    ("notification.triggers", "对价提醒、已读及开关"), ("filters.combinations", "跨字段AND/同字段OR"),
    ("quote.retry", "相同requestId重放修改不重复生效"),
    ("quote.unrefer-once", "原报价只能Unrefer一次且恢复参与去重"),
    ("quote.pending-delete", "未确认报价删除不入正式历史"),
    ("geography.mixed", "省与区县混合选择OR"),
    ("municipal.other", "城投其他限定城投债"),
)


def filter_plan(profile, config):
    pages = config.get("filterPages", PAGES)
    if len(set(pages)) != len(pages) or set(pages) - set(PAGES):
        raise ValueError("filterPages必须是六类页面的无重复子集")
    fields = FIELDS if profile == "functional" else ("liquidityGrade", "productType", "hasExerciseOption", "quantity")
    selected = config.get("filterFields", [])
    if set(selected) - set(FIELDS):
        raise ValueError("filterFields包含未列入典型场景的字段；请先更新独立预期和清单")
    if selected:
        fields = tuple(field for field in fields if field in selected)
    result = [(page, field, "EQ") for field in fields for page in ("today", "history") if page in pages]
    if profile == "functional":
        result += [(page, field, op) for field in NUMERIC if field in fields
                   for op in ("IN", "GT", "GTE", "LT", "LTE", "BETWEEN")
                   for page in ("today", "history") if page in pages]
        result += [(page, field, "EQ" if field == "hasExerciseOption" else "IN") for field in CROSS_PAGE if field in fields
                   for page in PAGES[2:] if page in pages]
        result += [(page, "remainingYears", "EXISTS") for page in ("today", "history") if page in pages]
    return result


def plan(profile, config):
    if profile not in ("read-only", "smoke", "functional"):
        raise ValueError("未知profile")
    slots = min(config.get("limits", {}).get("maxQuotes", 12) - 2, 4 if profile == "smoke" else 10)
    result = [{"id": "environment.ready", "description": "真实登录、DM/Base准备"}]
    for index in range(slots):
        for kind in ("identity", "option", "maturity"):
            result.append({"id": f"reference.{kind}.{index+1:02}", "description": f"样本{index+1}资料{kind}"})
    for item in config.get("referenceComparisons", []):
        result.append({"id": "reference.custom." + item["field"], "description": "独立SQL资料对照"})
    result += [{"id": key, "description": label} for key, label in (
        ("crm.query", "CRM列表/ID一致"), ("dictionary.contract", "当前筛选字段及操作符"),
        ("recommendation.contract", "推荐查询协议"), ("notification.readiness", "提醒读取及订阅"),
        ("validation.error", "非法条件拒绝"))]
    if profile != "read-only":
        result.append({"id": "parser.configured", "description": "真实解析及配置的黄金样本"})
        result += [{"id": key, "description": label} for key, label in BUSINESS]
        result += [{"id": "page."+page, "description": "页面集合、顺序及分页"} for page in config.get("filterPages", PAGES)]
        result += [{"id": f"filter.{page}.{field}.0.{op}", "description": f"{page}: {field} {op}"}
                   for page, field, op in filter_plan(profile, config)]
        result += [{"id": f"search.{page}.{field}", "description": "搜索正反例及与券条件AND"}
                   for page in ("today", "history") for field in ("bondSearchText", "institutionName", "ownerSearchText")]
        result += [{"id": "market.original."+kind, "description": "原报价计价方式/价格与收益率档位"} for kind in ("1", "2", "3")]
    ids = [item["id"] for item in result]
    if len(ids) != len(set(ids)):
        raise ValueError("用例ID重复")
    if len(result) >= 300:
        raise ValueError(f"计划{len(result)}例，必须小于300；运行前拒绝，不截断用例")
    for item in result:
        item.update(describe_case(item["id"]))
    return result
