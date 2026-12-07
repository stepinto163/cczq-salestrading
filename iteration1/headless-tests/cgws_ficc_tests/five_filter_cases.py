"""五项筛选的独立DM预期；不从服务结果反推期望、不补写上游字段。"""
from decimal import Decimal
from psycopg2 import sql

NCD_TYPES = {2: "STATE_OWNED", 3: "JOINT_STOCK", 4: "CITY_COMMERCIAL",
             5: "RURAL_COMMERCIAL", 8: "FOREIGN", 999: "OTHER"}
MUNICIPAL_LEVELS = {**dict.fromkeys((1, 2), "Province"),
                    **dict.fromkeys((3, 4, 6, 7, 8), "City"),
                    **dict.fromkeys((12, 14, 15), "District"),
                    **dict.fromkeys((9, 10, 11, 13), "Park"),
                    **dict.fromkeys((0, 5, 17, 18), "Other")}
OUTLOOKS = {1: "POSITIVE", 2: "STABLE", 3: "NEGATIVE", 4: "WATCH", 5: "WATCH", 6: "WATCH"}


def attributes(dm, row):
    values = dm.regions(row)
    outlook = dm.rows(sql.SQL("""SELECT cr.rating_outlook FROM {} cr
        JOIN {} cc ON cc.combination_code=cr.combination_code
        AND (cc.deleted=0 OR cc.deleted IS NULL)
        WHERE cc.bond_uni_code=%s AND cr.deleted=0 AND cr.rating_outlook IS NOT NULL
        ORDER BY cr.rating_date DESC NULLS LAST LIMIT 1""").format(dm.table("bond_rating"), dm.table("bond_code_convert")), (row["bond_uni_code"],))
    values.update(issueYear=row["bond_iss_year"], ncdType=NCD_TYPES.get(row["ncd_type"]),
                  municipalLevel=MUNICIPAL_LEVELS.get(row["udic_administrative_region"]),
                  isMunicipal=row["udic_status"] == 1,
                  ratingOutlook=OUTLOOKS.get(outlook[0]["rating_outlook"]) if outlook else None,
                  couponRate=row["latest_coupon_rate"])
    return values


def cases(expected):
    result = []
    for field in ("issueYear", "ncdType", "municipalLevel", "ratingOutlook", "region", "city", "district"):
        values = sorted({row[field] for row in expected.values() if row.get(field) is not None}, key=str)
        for value in values:
            wanted = {code for code, row in expected.items() if row.get(field) == value
                      and not (field == "municipalLevel" and value == "Other" and not row["isMunicipal"])}
            result.append((field + "-" + str(value), [{"field": field, "operator": "IN", "value": [value]}], wanted))
        if values:
            result.append((field + "-multi", [{"field": field, "operator": "IN", "value": values}],
                           {code for code, row in expected.items() if row.get(field) in values
                            and not (field == "municipalLevel" and row.get(field) == "Other" and not row["isMunicipal"])}))
    municipal_other = {code for code, row in expected.items()
                       if row.get("municipalLevel") == "Other" and row["isMunicipal"]}
    result.extend([
        ("municipal-other-eq", [{"field": "municipalLevel", "operator": "EQ", "value": "Other"}], municipal_other),
        ("municipal-other-false-conflict", [{"field": "municipalLevel", "operator": "EQ", "value": "Other"},
                                           {"field": "isMunicipal", "operator": "EQ", "value": False}], set()),
        ("municipal-other-true", [{"field": "municipalLevel", "operator": "EQ", "value": "Other"},
                                 {"field": "isMunicipal", "operator": "EQ", "value": True}], municipal_other)])
    for city in ("110000", "120000", "310000", "500000"):
        result.append(("municipality-city-" + city, [{"field": "city", "operator": "EQ", "value": city}],
                       {code for code, row in expected.items() if row.get("city") == city}))
    years = sorted({row["issueYear"] for row in expected.values() if row.get("issueYear") is not None})
    if years:
        result.append(("year-eq", [{"field": "issueYear", "operator": "EQ", "value": years[0]}],
                       {code for code, row in expected.items() if row.get("issueYear") == years[0]}))
        result.append(("year-miss", [{"field": "issueYear", "operator": "IN", "value": [1900, 1902]}], set()))
    for category in ("STATE_OWNED", "OTHER"):
        result.append(("ncd-year-and-" + category,
                       [{"field": "ncdType", "operator": "IN", "value": [category]},
                        {"field": "issueYear", "operator": "IN", "value": years}],
                       {code for code, row in expected.items()
                        if row.get("ncdType") == category and row.get("issueYear") in years}))
    coupons = sorted({Decimal(str(row["couponRate"])) for row in expected.values() if row.get("couponRate") is not None})
    if coupons:
        selected = [coupons[0], coupons[-1]]
        result.append(("coupon-numeric-in", [{"field": "couponRate", "operator": "IN", "value": list(map(str, selected))}],
                       {code for code, row in expected.items() if row.get("couponRate") in selected}))
    return result
