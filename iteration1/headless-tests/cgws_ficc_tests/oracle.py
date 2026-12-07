"""独立期望：DM字典的原值语义 + 明确的FICC接口代码，不调用被测Core。"""
from decimal import Decimal
from .five_filter_cases import MUNICIPAL_LEVELS, NCD_TYPES


# 来源：用户提供20261021字典；右侧为客户端现有协议码。
ENUMS = {
    "ncdType": ("ncd_type", {2: "STATE_OWNED", 3: "JOINT_STOCK", 4: "CITY_COMMERCIAL", 5: "RURAL_COMMERCIAL", 8: "FOREIGN"}),
    "listingStatus": ("listed_status", {0: "NOTSS", 1: "SS"}),
    "issueMethod": ("bond_offering_type", {1: "GM", 2: "SM", 3: "XGM"}),
    "listedMarket": ("second_market", {1: "SZSE", 2: "SSE", 3: "CIB", 78: "BSE"}),
    "ownershipType": ("business_filter_nature", {1: "YQ", 2: "GQ", 3: "MQ", 4: "Other", 5: "Other"}),
    "guaranteeType": ("guaranteed_status", {0: "WDB", 1: "YDB"}),
    "issuerRating": ("com_ext_rating_filter_mapping", {1: "AAA", 2: "AA+", 3: "AA", 4: "AA-", 5: "A+"}),
    "bondRating": ("bond_ext_rating_filter_mapping", {1: "AAA", 2: "AA+", 3: "AA", 4: "AA-", 5: "A+"}),
    "issuerCbrRating": ("cbr_com_rating_mapping", {1: "AAA+", 2: "AAA", 3: "AAA-", 4: "AA+", 5: "AA"}),
    "couponFrequency": ("interest_payment_frequency", {1: "Y1", 2: "M6", 4: "M3", 12: "M1"}),
    "couponType": ("coupon_rate_v3_filter_type", {1: "FIXED", 2: "FLOATING", 3: "FLOATING", 4: "FLOATING", 5: "FLOATING"}),
    "rateIndex": ("coupon_rate_v3_filter_type", {1: "Regular", 2: "Depo", 3: "LPR", 4: "Shibor", 5: "OTHER"}),
    "localGovernmentType": ("local_bond_type", {1: "Normal", 2: "Special"}),
    "marketMakerTags": ("market_maker", {1: "SSE_RATE", 2: "SSE_CREDIT", 3: "SZSE_RATE", 4: "SZSE_CREDIT"}),
    "repaymentType": ("prepayment_status", {0: "DQCF", 1: "TQHB"}),
    "localGovernmentUse": ("fund_use_type", {1: "NEW", 2: "REFINANCE", 3: "REPLACEMENT", 4: "SPECIAL_REPLACEMENT"}),
    "bankType": ("bank_type", {1: "OTHER", 2: "STATE_OWNED", 3: "GF", 4: "CS", 5: "NS", 6: "OTHER", 7: "OTHER", 8: "FOREIGN", 9: "OTHER", 10: "OTHER", 11: "OTHER", 12: "FOREIGN", 13: "OTHER", 14: "OTHER", 15: "FOREIGN", 99: "OTHER"}),
    "bondSubtype": ("bond_filter_type", {1: "National", 2: "Other", 3: "CDB", 5: "LGB", 6: "CP", 7: "MTN", 8: "EnterpriseBond", 9: "CorporatebBonds", 10: "FINANCIAL_BOND", 11: "CONVERTIBLE_BOND", 12: "CONVERTIBLE_BOND", 13: "ABS", 14: "PPN", 15: "NCD", 16: "AGB", 17: "NEB", 18: "NCD", 19: "NCD", 20: "NCD", 21: "NCD", 22: "NCD", 23: "NCD", 999: "Other"}),
}
BOOLEANS = {
    "isMunicipal": "udic_status", "isCrossMarket": "cross_market_status", "isMortgage": "pledge_status",
    "isPerpetual": "perpetual_status", "isSubordinated": "subordinated_status", "isTaxExempt": "tax_free_status",
}
NUMBERS = {"liquidityScore": "liquidity_score", "couponRate": "latest_coupon_rate", "issueYear": "bond_iss_year",
           "valuationCleanPrice": "cb_net_price", "valuationYield": "cb_ytm", "csiValuationYield": "cs_ytm", "outstandingAmount": "bond_balance"}
TEXT = {"issuerId": "com_uni_code", "issuerName": "com_short_name", "guarantorName": "guarantor_full_name",
        "industry": "indu_level1_code", "securityName": "bond_short_name"}
TAGS = {"tier1_status": "YHYX", "tier2_status": "YHEJ", "corporate_finance_status": "SJZ",
        "udic_status": "CTZ", "green_bond_status": "LZ", "pledge_status": "PLEDGEABLE",
        "cross_market_status": "CROSS_MARKET", "tlac_bond_status": "TLAC", "railway_status": "TD",
        "real_estate_status": "DC", "insurance_second_status": "BXCJ", "sti_status": "KC"}
TAGS.update({"policy_bank_sub_bond_status": "POLICY_BANK_SUBORDINATED", "without_holiday_status": "EXCLUDE_HOLIDAYS",
             "electricity_status": "OVERCAPACITY", "steel_status": "OVERCAPACITY", "coal_status": "OVERCAPACITY",
             "cement_status": "OVERCAPACITY", "transport_status": "OVERCAPACITY",
             "security_general_status": "SECURITIES_COMPANY_BOND", "security_second_status": "SECURITIES_COMPANY_BOND",
             "security_inst_cp_bond_status": "SECURITIES_COMPANY_BOND"})


def liquidity_grade(value):
    if value is None:
        return None
    value = Decimal(str(value))
    # FICC已确认五档聚合；字典离散分数90/70/50/25在所属高档。
    for grade, minimum in [("S", 90), ("A", 70), ("B", 50), ("C", 25), ("D", 0)]:
        if minimum <= value <= 100:
            return grade
    return None


def product_type(row):
    kind = row.get("bond_filter_type")
    if kind in (15, 18, 19, 20, 21, 22, 23):
        return "NCD"
    if kind in (1, 2, 3, 4, 5, 16, 17):
        return "RATE"
    return "CREDIT" if kind is not None else None


def remaining_years(days):
    """V1.10.24：Core当前DM快照的剩余天数/365，缺失保持缺失。"""
    if days is None:
        return None
    return Decimal(str(float(days) / 365.0))


def values(row):
    result = {field: mapping.get(row.get(column)) for field, (column, mapping) in ENUMS.items()}
    result.update({field: row.get(column) == 1 for field, column in BOOLEANS.items()})
    result.update({field: Decimal(str(row[column])) if row.get(column) is not None else None
                   for field, column in NUMBERS.items()})
    result.update({field: str(row[column]).strip() if row.get(column) not in (None, "", 0) else None
                   for field, column in TEXT.items()})
    result["securityId"] = str(row["bond_code"]).strip()
    result["liquidityGrade"] = liquidity_grade(row.get("liquidity_score"))
    result["productType"] = product_type(row)
    # Core已确认：0含权，1不含权，2永续；未知布尔为false，条款保持缺失。
    result["hasExerciseOption"] = row.get("embedded_option") == 0
    embedded = row.get("embedded_option")
    result["optionType"] = ("NON" if embedded in (1, 2) else
                            "CNP" if embedded == 0 and row.get("put_option_status") == 1 and row.get("redeem_status") == 1 else
                            "PUT" if embedded == 0 and row.get("put_option_status") == 1 else
                            "CAL" if embedded == 0 and row.get("redeem_status") == 1 else None)
    result["ncdType"] = NCD_TYPES.get(row.get("ncd_type"))
    result["municipalLevel"] = MUNICIPAL_LEVELS.get(row.get("udic_administrative_region"))
    result["isPreListing"] = row.get("issue_status") == 0
    result["remainingYears"] = remaining_years(row.get("remaining_tenor_day"))
    # 已核对Core iteration_0.1.1契约：200仍属投机级，210/220为风险级。
    yy = row.get("com_yy_rating_v2_mapping")
    if yy in range(30, 111, 10):
        result["yyRating"] = "INVESTMENT_GRADE"
    elif yy in range(120, 201, 10):
        result["yyRating"] = "SPECULATIVE_GRADE"
    elif yy in (210, 220):
        result["yyRating"] = "HIGH_RISK"
    else:
        result["yyRating"] = None
    result["hotTags"] = {tag for column, tag in TAGS.items() if row.get(column) == 1} or None
    implied = row.get("bond_implied_rating")
    result["bondCbrRating"] = str(implied).replace("AA(2)", "AA2") if implied not in (None, "", "--") else None
    result.update(row.get("_expected", {}))
    return result


def matches(actual, operator, expected):
    if operator == "EXISTS":
        return (actual is not None) == expected
    if actual is None:
        return False
    if isinstance(actual, set):
        return bool(actual.intersection(expected if operator == "IN" else [expected]))
    if operator == "EQ":
        return actual == expected
    if operator == "IN":
        return actual in expected
    if operator == "CONTAINS":
        return str(expected).casefold() in str(actual).casefold()
    if operator == "BETWEEN":
        return Decimal(str(expected[0])) <= Decimal(str(actual)) <= Decimal(str(expected[1]))
    left, right = Decimal(str(actual)), Decimal(str(expected))
    return {"GT": left > right, "GTE": left >= right, "LT": left < right, "LTE": left <= right}[operator]


def choose_samples(rows, count, preferred=()):
    """贪心覆盖不同真实属性，相同候选输入保持稳定排序；不更改任何源数据。"""
    dimensions = ["embedded_option", "liquidity_score", "bond_filter_type", "com_ext_rating_filter_mapping",
                  "bond_ext_rating_filter_mapping", "province_uni_code", "maturity_date", "ncd_type"]
    candidates = sorted(rows, key=lambda row: str(row["bond_code"]))
    selected, covered = [], set()
    for code in preferred:
        match = next((row for row in candidates if str(row["bond_code"]) == code), None)
        if match:
            selected.append(match)
            candidates.remove(match)
            covered.update((key, str(match.get(key))) for key in dimensions)
    # 优先保证信用/存单/利率都可测试，避免多样性评分只选中信用券。
    for market in ("RATE", "NCD", "CREDIT"):
        if len(selected) >= count:
            break
        if not any(product_type(row) == market for row in selected):
            match = next((row for row in candidates if product_type(row) == market), None)
            if match:
                selected.append(match)
                candidates.remove(match)
                covered.update((key, str(match.get(key))) for key in dimensions)
    while candidates and len(selected) < count:
        row = max(candidates, key=lambda item: sum((key, str(item.get(key))) not in covered for key in dimensions))
        selected.append(row)
        covered.update((key, str(row.get(key))) for key in dimensions)
        candidates.remove(row)
    return selected[:count]
