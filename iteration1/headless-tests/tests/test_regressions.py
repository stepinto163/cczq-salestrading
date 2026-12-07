"""验证独立测试期望与报告不会把空交集、失败或缺覆盖写成通过。"""
import unittest

from cgws_ficc_tests.search_regression_cases import expected_ids, mixed_cases
from run_regressions import classify


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.quotes = {'a': {'securityId': 'BOND', 'ownerUserId': 'u', 'institutionName': '机构甲',
                             'price': '2.5', 'quoteType': '1'},
                       'b': {'securityId': 'OTHER', 'ownerUserId': 'v', 'institutionName': '机构乙',
                             'price': '100', 'quoteType': '2'}}
        self.references = {'BOND': {'securityName': '债券甲'}, 'OTHER': {'securityName': '债券乙'}}
        self.attributes = {'BOND': {'bondRating': 'AAA', 'issuerRating': 'AA+', 'region': '320000',
                                    'city': '320900', 'district': '320981'}, 'OTHER': {}}

    def match(self, conditions):
        return expected_ids(self.quotes, self.references, {'u': 'Test2', 'v': 'Adrian'}, self.attributes, conditions)

    def test_mixed_positive_and_negative_boundaries(self):
        cases, gaps = mixed_cases(self.attributes, 'BOND', '机构甲', 'test2', '2.5',
                                  {'region': '110000', 'city': '110102', 'district': '110101'})
        self.assertEqual([], gaps)
        for name, conditions in cases:
            with self.subTest(case=name):
                expected = set() if name.endswith('-miss') or name == 'priceTypeConflict' else {'a'}
                self.assertEqual(expected, self.match(conditions))

    def test_same_field_or_different_fields_and(self):
        owners = [{'field': 'ownerSearchText', 'operator': 'CONTAINS', 'value': value} for value in ('test2', 'adrian')]
        self.assertEqual({'a', 'b'}, self.match(owners))
        self.assertEqual({'a'}, self.match(owners + [{'field': 'bondRating', 'operator': 'IN', 'value': ['AAA']}]))

    def test_missing_dm_is_explicit_gap(self):
        _, gaps = mixed_cases({'BOND': {}}, 'BOND', '机构甲', 'test2', '2.5')
        self.assertEqual(5, len(gaps))

    def test_literal_special_characters_are_not_wildcards(self):
        self.assertEqual(set(), self.match([{'field': 'institutionName', 'operator': 'CONTAINS', 'value': '%_'}]))

    def test_report_requires_process_success_and_assertions(self):
        self.assertEqual('FAIL', classify(1, {'passed': True}))
        self.assertEqual('FAIL', classify(0, {}))
        self.assertEqual('FAIL', classify(0, {'passed': True, 'cleanupErrors': ['x']}))
        self.assertEqual('BLOCKED', classify(0, {'passed': True, 'coverageGaps': ['district']}))
        self.assertEqual('PASS', classify(0, {'passed': True}))
        self.assertEqual('PASS', classify(0, {'beforeRestartPassed': True}, True))


if __name__ == '__main__':
    unittest.main()
