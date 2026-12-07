"""清单上限、计划完整性和参数保护；非业务服务验收。"""
import json
from pathlib import Path
import tempfile
import unittest

from cgws_ficc_tests.catalog import plan
from cgws_ficc_tests.report import Report
from run import configuration


class CatalogTests(unittest.TestCase):
    def test_fixed_count_below_300(self):
        self.assertEqual(219, len(plan("functional", {})))
        for profile in ("read-only", "smoke", "functional"):
            cases = plan(profile, {"limits": {"sampleRows": 1000, "maxQuotes": 50}})
            self.assertLess(len(cases), 300)
            self.assertEqual(len(cases), len({case["id"] for case in cases}))

    def test_preflight_rejects_oversized_custom_plan(self):
        config = {"referenceComparisons": [{"field": str(i)} for i in range(100)]}
        with self.assertRaises(ValueError):
            plan("functional", config)

    def test_unsupported_page_is_not_silently_skipped(self):
        with self.assertRaises(ValueError):
            plan("functional", {"filterPages": ["unknown"]})

    def test_no_bridge_required_and_write_switch_boolean(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"allowWrites":false}', encoding="utf-8")
            self.assertNotIn("bridge", configuration(path))
            path.write_text('{"allowWrites":"false"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                configuration(path)

    def test_unexecuted_plan_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Report(Path(directory) / "report", "test")
            report.plan = [{"id": "missing", "description": "没有执行"}]
            report.complete_plan()
            report.complete_plan()
            result = report.save()
            report.close()
            self.assertEqual({"BLOCKED": 1}, result["counts"])
            self.assertFalse(result["allPassed"])

    def test_old_numeric_and_new_region_regressions_planned(self):
        ids = {item["id"] for item in plan("functional", {})}
        for item in ("quote.unrefer-once", "geography.mixed", "municipal.other",
                     "filter.history.remainingYears.0.BETWEEN", "filter.today.issueYear.0.GT",
                     "search.history.ownerSearchText", "market.original.2"):
            self.assertIn(item, ids)
