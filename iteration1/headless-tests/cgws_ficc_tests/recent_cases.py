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
        """测试目的：验证同requestId重复修改的幂等性
        测试输入：同一修改请求将数量设17，使用相同requestId发送两次
        预期输出：两次results完全一致，重复调用不增加revision
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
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
        """目的：验证原报价只能恢复一次，恢复的新报价参与六要素去重。
        输入：真实机构/联系人、相同归属人/方向/券/清算速度的原报价及替代报价。
        预期：首次恢复使替代报价REFERRED；再次恢复原报价返回1005。
        前提：缺少机构或联系人时先BLOCKED，不能创建无对手方报价后判去重失败。
        """
        counterparty = self.config.get("testCounterparty", {})
        if not all(str(counterparty.get(key) or "").strip() for key in ("institutionId", "contactId")):
            raise Blocked("六要素去重需要真实testCounterparty.institutionId/contactId；未写入测试报价")
        original = self.create(self.samples[0], flags={"settlType": "1"})
        self.refer_current(original["quoteId"])
        replacement = self.create(self.samples[0], flags={"settlType": "1"})
        # 以真实创建响应核对六个键，防止服务端清空无效CRM关联后误判去重。
        keys = ("ownerUserId", "side", "securityId", "settlType", "institutionId", "contactId")
        check(all(original.get(key) and original.get(key) == replacement.get(key) for key in keys),
              "去重前提不成立：创建响应的六要素为空或不一致，请核对CRM关联")
        referred = self.get(original["quoteId"])
        body = {"quoteId": referred["quoteId"], "expectedRevision": referred["revision"]}
        restored = self.write("unrefer", body)
        check(self.get(replacement["quoteId"])["status"] == "REFERRED", "Unrefer未把同六要素旧有效报价撤销")
        duplicate = self.api("ficc.quote.unrefer", {"quotes": [body]})["results"][0]
        check(duplicate["Code"] == "1005", "同一原报价第二次Unrefer没有拒绝")
        self.refer_current(restored["quoteId"])

    def pending_delete_case(self):
        """测试目的：防止未确认报价删除后污染正式历史
        测试输入：创建PENDING_CONFIRM后调用delete并等待持久化
        预期输出：数据库状态DELETED，正式每日历史无此报价；不声称覆盖跨日日终
        测试前提：真实服务可达，使用专用测试账户和DM真实样本
        """
        draft = self.create(self.samples[0], confirmed=False, flags={"settlType": "1"})
        self.write("delete", {"quoteId": draft["quoteId"], "expectedRevision": draft["revision"]})
        self.eventual(lambda: self.ficc.quote(draft["quoteId"]),
                      lambda row: row is not None and row["status"] == "DELETED", "删除尚未落库")
        check(not self.ficc.history(draft["quoteId"]), "未确认报价进入正式历史")

    def compare_cohort(self, page, conditions, expected):
        rows, _ = self.query_page(page, conditions)
        actual = {row["quoteId"] for row in rows} & set(self.fixtures)
        self.report.evidence({"kind": "cohortComparison", "page": page, "conditions": conditions,
                              "expectedQuoteIds": sorted(expected), "actualQuoteIds": sorted(actual),
                              "missingQuoteIds": sorted(expected - actual), "extraQuoteIds": sorted(actual - expected)})
        check(actual == expected, f"{page}条件={conditions}，漏{len(expected-actual)}多{len(actual-expected)}；详情见evidence.jsonl")

    def geography_case(self):
        """测试目的：验证省与异省区县混选
        测试输入：geographyCode IN [某省代码, 另一省某区县代码]，分别查询今日与历史
        预期输出：匹配该省全部样本或指定区县样本，二者OR
        测试前提：真实样本包含某省及另一省区县，否则BLOCKED
        """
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
        """测试目的：验证城投其他不能命中非城投
        测试输入：今日/历史municipalLevel EQ Other
        预期输出：只命中isMunicipal=true且层级Other的样本
        测试前提：必须同时有Other层级的城投与非城投正反例
        """
        attrs = {qid: values(f["sample"]) for qid, f in self.fixtures.items()}
        expected = {qid for qid, row in attrs.items() if row.get("municipalLevel") == "Other" and row.get("isMunicipal")}
        if not expected or not any(row.get("municipalLevel") == "Other" and not row.get("isMunicipal") for row in attrs.values()):
            raise Blocked("需要其他层级的城投和非城投两个真实样本")
        for page in ("today", "history"):
            self.compare_cohort(page, [{"field": "municipalLevel", "operator": "EQ", "value": "Other"}], expected)

    def search_case(self, page, field):
        """测试目的：验证独立搜索与券条件AND、无命中负例。
        测试输入：代码主体/真实机构名称/登录用户名，再替换为随机不存在字符串。
        预期输出：正例仅本轮同券报价，负例为空；实际条件与差异集合写入证据。
        """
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
        """测试目的：分别验证收益率、净价、全价原价展示和并列档位。
        测试输入：两个用户、同券同方向同价格，quoteType=1/2/3。
        预期输出：MDEntryPx保持原报价、PriceType分别3/1/2；同收益率共享MDPriceLevel。
        测试前提：真实计算器在期限内返回两条完整行情；净价/全价不携带默认yieldType。
        """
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
