"""QA回邮暴露的工具错误回归；仅验证工具本身，不替代真实服务验收。"""
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
import tempfile
import unittest
from pathlib import Path

from cgws_ficc_tests.catalog import plan
from cgws_ficc_tests.oracle import values
from cgws_ficc_tests.report import Blocked, Report
from cgws_ficc_tests.suite import Suite, scoped_conditions


class QaRegressionTests(unittest.TestCase):
    def test_single_bond_search_is_not_widened_by_same_field_or(self):
        """目的：复现QA交易员搜索多9条的请求构造原因。
        输入：10只券的安全范围，加securityId EQ首券和ownerSearchText条件。
        预期：只保留单券EQ与交易员条件，不能再追加全样本securityId IN形成OR。
        """
        codes = [f"TEST{i}.IB" for i in range(10)]
        predicates = [{"field": "securityId", "operator": "EQ", "value": codes[0]},
                      {"field": "ownerSearchText", "operator": "CONTAINS", "value": "tester"}]
        result = scoped_conditions(codes, predicates)
        self.assertEqual(predicates, result)
        self.assertIsNot(predicates, result)
        self.assertEqual(1, sum(item["field"] == "securityId" for item in result))

    def test_query_scope_is_added_only_when_absent(self):
        """目的：保留无显式券条件时的查询范围保护。
        输入：仅price GTE条件，以及越界券码/不支持的券操作符。
        预期：前者补样本IN，后两者在发请求前拒绝。
        """
        predicates = [{"field": "price", "operator": "GTE", "value": "2"}]
        self.assertEqual("IN", scoped_conditions(["TEST.IB"], predicates)[0]["operator"])
        self.assertEqual(1, len(predicates))
        for clause in ({"field": "securityId", "operator": "EQ", "value": "OUTSIDE.IB"},
                       {"field": "securityId", "operator": "CONTAINS", "value": "TEST"}):
            with self.assertRaises(AssertionError):
                scoped_conditions(["TEST.IB"], [clause])

    def suite(self):
        """创建不连接网络的工具对象，用于检查实际生成的请求。"""
        suite = Suite({}, SimpleNamespace(directory=Path("."), run_id="selftest", case=Mock()), "functional")
        suite.today = date(2026, 12, 7)
        suite.writes = Mock()
        suite.save_cleanup = Mock()
        suite.remember = lambda kind, identifier, **extra: suite.cleanup_items.append(
            {"kind": kind, "id": identifier, "done": False, **extra})
        suite.write = Mock(return_value={"quoteId": "test-created"})
        suite.get = Mock(return_value={"quoteId": "test-created"})
        return suite

    def test_quote_type_payload(self):
        """目的：防止净价/全价误带默认收益率口径。
        输入：分别用quoteType=1/2/3调用真实create帮助函数。
        预期：1携带yieldType=1，2/3不含yieldType；源样本不变。
        """
        sample = {"bond_code": "test.IB"}
        for kind in ("1", "2", "3"):
            with self.subTest(kind=kind):
                suite = self.suite()
                suite.create(sample, flags={"quoteType": kind})
                payload = suite.write.call_args.args[1]
                self.assertEqual(kind, payload["quoteType"])
                self.assertEqual(kind == "1", "yieldType" in payload)
                if kind == "1":
                    self.assertEqual("1", payload["yieldType"])
        self.assertEqual({"bond_code": "test.IB"}, sample)

    def test_explicit_invalid_input_not_silently_repaired(self):
        """目的：保持负例可测，不掩盖主动传入的错误字段。
        输入：显式quoteType=2且yieldType=1。
        预期：帮助函数保留非法组合，交由真实服务验证拒绝。
        """
        suite = self.suite()
        suite.create({"bond_code": "test.IB"}, flags={"quoteType": "2", "yieldType": "1"})
        self.assertEqual("1", suite.write.call_args.args[1]["yieldType"])

    def test_unrefer_requires_counterparty_before_writing(self):
        """目的：无真实对手方时不能误判六要素去重失败。
        输入：无机构/联系人、仅机构、空白联系人三种配置。
        预期：BLOCKED，create和任何写请求均未执行。
        """
        for pair in ({}, {"institutionId": "i"}, {"institutionId": "i", "contactId": " "}):
            suite = self.suite()
            suite.config["testCounterparty"] = pair
            suite.create = Mock()
            with self.assertRaises(Blocked):
                suite.unrefer_once_case()
            suite.create.assert_not_called()
            suite.write.assert_not_called()

    def test_yy_rating_boundaries(self):
        """目的：锁定已核对的YY协议枚举和200分边界。
        输入：110/120/190/200/210/220/未知及缺失。
        预期：110投资级，120..200投机级，210/220 HIGH_RISK，未知保持缺失。
        """
        expected = {110: "INVESTMENT_GRADE", 120: "SPECULATIVE_GRADE", 190: "SPECULATIVE_GRADE",
                    200: "SPECULATIVE_GRADE", 210: "HIGH_RISK", 220: "HIGH_RISK", 999: None, None: None}
        for raw, value in expected.items():
            self.assertEqual(value, values({"bond_code": "test.IB", "com_yy_rating_v2_mapping": raw})["yyRating"])

    def test_ownership_contract_and_unknown(self):
        """目的：避免将未定义企业性质猜成Other。
        输入：DM business_filter_nature=1/2/3/4/5/999/缺失。
        预期：YQ/GQ/MQ/Other/Other/缺失/缺失，与已核对Core默认协议一致。
        """
        for raw, expected in ((1, "YQ"), (2, "GQ"), (3, "MQ"), (4, "Other"), (5, "Other"), (999, None), (None, None)):
            self.assertEqual(expected, values({"bond_code": "test.IB", "business_filter_nature": raw})["ownershipType"])

    def test_every_planned_case_has_specific_notes(self):
        """目的：确保每个业务用例都有可读的目的/输入/预期/前提。
        输入：三个profile及自定义资料字段的计划。
        预期：每条四项说明非空，筛选说明具体包含字段和操作符；functional仍219例。
        """
        for profile in ("read-only", "smoke", "functional"):
            for case in plan(profile, {"referenceComparisons": [{"field": "valuationYield"}]}):
                for key in ("purpose", "inputs", "expected", "preconditions"):
                    self.assertTrue(case[key].strip(), (case["id"], key))
                if case["id"].startswith("filter."):
                    _, _, field, _, operator = case["id"].split(".")
                    self.assertIn(field, case["inputs"])
                    self.assertIn(operator, case["inputs"])
        self.assertEqual(219, len(plan("functional", {})))

    def test_report_keeps_notes_for_pass_and_blocked(self):
        """目的：运行报告不能遗漏未执行用例的说明。
        输入：两条已登记用例，仅执行第一条。
        预期：PASS和BLOCKED均保留四项说明，Markdown含中文说明。
        """
        with tempfile.TemporaryDirectory() as folder:
            report = Report(Path(folder) / "report", "selftest")
            try:
                report.plan = plan("read-only", {})[:2]
                report.case("environment.ready", "环境", "工具自测", lambda: None)
                report.complete_plan()
                result = report.save()
                self.assertEqual({"PASS": 1, "BLOCKED": 1}, result["counts"])
                self.assertTrue(all(case["expected"] for case in result["cases"]))
                self.assertIn("测试输入", (report.directory / "report.md").read_text(encoding="utf-8"))
            finally:
                report.close()
