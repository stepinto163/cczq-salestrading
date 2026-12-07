"""近期修复的典型真实接口场景；与旧完整专项脚本分开计数。"""
from decimal import Decimal
import time
import uuid

from .oracle import values
from .report import Blocked


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


class RecentCases:
    def eventual(self, probe, predicate, reason):
        deadline = time.monotonic() + self.limits.get("pushTimeoutSeconds", 12)
        while True:
            result = probe()
            if predicate(result):
                return result
            if time.monotonic() >= deadline:
                raise AssertionError(reason)
            time.sleep(.2)

    def retry_case(self):
        quote = self.create(self.samples[0], flags={"settlType": "1"})
        request = {"requestId": "HL-replay-" + uuid.uuid4().hex, "quotes": [
            {"quoteId": quote["quoteId"], "expectedRevision": quote["revision"], "quantity": "17"}]}
        first = self.api("ficc.quote.update", request)
        second = self.api("ficc.quote.update", request)
        check(first["results"][0]["Code"] == "0000", "首次修改失败")
        check(second["results"] == first["results"], "同requestId重放没有返回相同业务结果")
        check(self.get(quote["quoteId"])["revision"] == first["results"][0]["revision"], "重放增加了版本")
        self.refer_current(quote["quoteId"])

    def refer_current(self, identifier):
        quote = self.get(identifier)
        if quote["status"] == "ACTIVE":
            self.write("refer", {"quoteId": identifier, "expectedRevision": quote["revision"]})

    def unrefer_once_case(self):
        original = self.create(self.samples[0], flags={"settlType": "1"})
        self.refer_current(original["quoteId"])
        replacement = self.create(self.samples[0], flags={"settlType": "1"})
        referred = self.get(original["quoteId"])
        body = {"quoteId": referred["quoteId"], "expectedRevision": referred["revision"]}
        restored = self.write("unrefer", body)
        check(self.get(replacement["quoteId"])["status"] == "REFERRED", "Unrefer未把同六要素旧有效报价撤销")
        duplicate = self.api("ficc.quote.unrefer", {"quotes": [body]})["results"][0]
        check(duplicate["Code"] == "1005", "同一原报价第二次Unrefer没有拒绝")
        self.refer_current(restored["quoteId"])

    def pending_delete_case(self):
        draft = self.create(self.samples[0], confirmed=False, flags={"settlType": "1"})
        self.write("delete", {"quoteId": draft["quoteId"], "expectedRevision": draft["revision"]})
        self.eventual(lambda: self.ficc.quote(draft["quoteId"]),
                      lambda row: row is not None and row["status"] == "DELETED", "删除尚未落库")
        check(not self.ficc.history(draft["quoteId"]), "未确认报价进入正式历史")

    def compare_cohort(self, page, conditions, expected):
        rows, _ = self.query_page(page, conditions)
        actual = {row["quoteId"] for row in rows} & set(self.fixtures)
        check(actual == expected, f"{page}漏{len(expected-actual)}多{len(actual-expected)}")

    def geography_case(self):
        attrs = {qid: values(f["sample"]) for qid, f in self.fixtures.items()}
        provinces = sorted({r.get("region") for r in attrs.values() if r.get("region")})
        if not provinces:
            raise Blocked("缺少真实地区样本")
        province = provinces[0]
        district = next((r["district"] for r in attrs.values() if r.get("district") and r.get("region") != province), None)
        if not district:
            raise Blocked("缺少另一省的区县样本，不能冒充混选验证")
        expected = {qid for qid, r in attrs.items() if r.get("region") == province or r.get("district") == district}
        for page in ("today", "history"):
            self.compare_cohort(page, [{"field": "geographyCode", "operator": "IN", "value": [province, district]}], expected)

    def municipal_case(self):
        attrs = {qid: values(f["sample"]) for qid, f in self.fixtures.items()}
        expected = {qid for qid, row in attrs.items() if row.get("municipalLevel") == "Other" and row.get("isMunicipal")}
        if not expected or not any(row.get("municipalLevel") == "Other" and not row.get("isMunicipal") for row in attrs.values()):
            raise Blocked("需要其他层级的城投和非城投两个真实样本")
        for page in ("today", "history"):
            self.compare_cohort(page, [{"field": "municipalLevel", "operator": "EQ", "value": "Other"}], expected)

    def search_case(self, page, field):
        first_id, first = next(iter(self.fixtures.items()))
        quote = self.get(first_id)
        code = quote["securityId"]
        if field == "bondSearchText":
            text = code.split(".")[0]
        elif field == "institutionName":
            text = quote.get("institutionName")
            if not text:
                raise Blocked("样本没有匹配CRM机构，需配置testCounterparty为真实机构和联系人ID")
        else:
            text = self.config["accounts"]["trader"]["username"]
        conditions = [{"field": "securityId", "operator": "EQ", "value": code},
                      {"field": field, "operator": "CONTAINS", "value": text}]
        expected = {qid for qid, fixture in self.fixtures.items() if fixture["quote"]["securityId"] == code}
        self.compare_cohort(page, conditions, expected)
        conditions[1]["value"] = "HL-NO-MATCH-" + uuid.uuid4().hex
        self.compare_cohort(page, conditions, set())

    def market_original_case(self, kind):
        # 同价不同归属人避免六要素去重，核对收益率并列档位。
        other = self.client("observer")
        price = {"1": "2.5000", "2": "101.3330", "3": "103.8934"}[kind]
        flags = {"quoteType": kind, "price": price, "settlType": "1"}
        created = []
        try:
            for client in (self.gateway, other):
                quote = self.create(self.samples[0], gateway=client, flags=flags)
                created.append((client, quote["quoteId"]))
            ids = {qid for _, qid in created}
            def read():
                data = self.api("ficc.price.query", {"securityIds": [str(self.samples[0]["bond_code"])], "mode": "FULL"})
                return [entry for book in data["prices"] for entry in book["marketData"]["NoMDEntries"]
                        if entry["MDEntryID"].removeprefix("FICC:") in ids]
            rows = self.eventual(read, lambda r: len(r) == 2 and all(e.get("Yield") is not None for e in r),
                                 "真实计算器尚未返回两条完整行情")
            for row in rows:
                check(Decimal(row["MDEntryPx"]) == Decimal(price), "行情报价被替换为比较收益率")
                check(row["PriceType"] == {"1": "3", "2": "1", "3": "2"}[kind], "行情计价方式错误")
                check("comparableYield" not in row, "不应增加另一个收益率字段")
                check(int(row["MDPriceLevel"]) > 0, "缺少排序档位")
            check(Decimal(rows[0]["Yield"]) == Decimal(rows[1]["Yield"]), "相同报价的到期收益率不一致")
            check(rows[0].get("YieldToExecution") == rows[1].get("YieldToExecution"), "相同报价的行权收益率不一致")
            check(rows[0]["MDPriceLevel"] == rows[1]["MDPriceLevel"], "同收益率没有共享档位")
        finally:
            for client, qid in created:
                quote = self.get(qid, client)
                if quote["status"] == "ACTIVE":
                    self.write("refer", {"quoteId": qid, "expectedRevision": quote["revision"]}, gateway=client)
