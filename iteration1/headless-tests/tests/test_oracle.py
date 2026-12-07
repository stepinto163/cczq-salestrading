"""独立预期与覆盖报告自身的边界测试；不能代替真实服务验收。"""
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from cgws_ficc_tests.oracle import liquidity_grade, matches, values, choose_samples, remaining_years
from cgws_ficc_tests.report import Report, Blocked


class OracleTests(unittest.TestCase):
    def test_all_official_liquidity_scores(self):
        for grade, scores in {"S": [90, 95, 100], "A": [70, 80, 85], "B": [50, 55, 60],
                              "C": [25, 30, 35], "D": [0, 3, 5, 10]}.items():
            for score in scores:
                self.assertEqual(grade, liquidity_grade(score))

    def test_liquidity_boundaries_and_missing(self):
        for raw, grade in [("89.999", "A"), ("69.999", "B"), ("49.999", "C"), ("24.999", "D"),
                           (None, None), (-1, None), (101, None)]:
            self.assertEqual(grade, liquidity_grade(raw))

    def test_option_dictionary_not_truthiness(self):
        for raw, expected in [(0, True), (1, False), (2, False), (None, False)]:
            self.assertIs(expected, values({"bond_code": "X.IB", "embedded_option": raw})["hasExerciseOption"])

    def test_numeric_filter_edges(self):
        self.assertTrue(matches(Decimal("2"), "BETWEEN", ["2", "3"]))
        self.assertTrue(matches(Decimal("3"), "BETWEEN", ["2", "3"]))
        self.assertFalse(matches(Decimal("3.001"), "BETWEEN", ["2", "3"]))
        self.assertFalse(matches(None, "EQ", 0))
        self.assertTrue(matches(None, "EXISTS", False))

    def test_sampler_keeps_three_markets(self):
        rows = [{"bond_code": str(i), "bond_filter_type": kind} for i, kind in enumerate([6, 6, 7, 18, 1])]
        self.assertEqual({1, 6, 18}, {row["bond_filter_type"] for row in choose_samples(rows, 3)})

    def test_remaining_years_uses_dm_snapshot_days(self):
        self.assertEqual(Decimal("1.0"), remaining_years(365))
        self.assertEqual(Decimal("0.0"), remaining_years(0))
        self.assertEqual(Decimal(str(366 / 365)), remaining_years(366))
        self.assertIsNone(remaining_years(None))
        row = {"bond_code": "X.IB", "remaining_tenor_day": 365, "maturity_date": "2099-01-01"}
        self.assertEqual(Decimal("1.0"), values(row)["remainingYears"])

    def test_failure_and_block_are_not_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Report(Path(temporary) / "test", "test")
            def blocked():
                raise Blocked("缺少真实样本")
            def failed():
                raise AssertionError("不同")
            report.case("blocked", "页面", "缺样本", blocked)
            report.case("failed", "页面", "断言", failed)
            summary = report.save()
            self.assertEqual({"BLOCKED": 1, "FAIL": 1}, summary["counts"])
            self.assertFalse(summary["coverageComplete"])
            report.close()


if __name__ == "__main__":
    unittest.main()
