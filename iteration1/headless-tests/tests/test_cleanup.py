"""验证双账户与失败路径的资源释放，不把这些替身断言当服务功能验收。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from cgws_ficc_tests.suite import Suite


class CleanupTests(unittest.TestCase):
    def test_both_gateway_sessions_and_databases_close(self):
        with tempfile.TemporaryDirectory() as directory:
            report = SimpleNamespace(directory=Path(directory), case=Mock())
            suite = Suite({}, report, "smoke")
            first, second = Mock(), Mock()
            suite.gateway = first
            suite.clients = {"trader": first, "observer": second}
            suite.dm, suite.ficc = Mock(), Mock()
            suite.close()
            first.close.assert_called_once()
            second.close.assert_called_once()
            suite.dm.close.assert_called_once()
            suite.ficc.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
