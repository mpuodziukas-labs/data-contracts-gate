"""Exact-limit and hostile-input tests, one test per case in checks.BOUNDARY_CASES.

Run: /usr/bin/python3 -I tests/test_boundary.py
Set DCG_ENGINE to a file path to test a different engine copy.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checks  # noqa: E402

ENGINE = checks.load_engine()


class TestBoundary(unittest.TestCase):
    pass


def _make(fn):
    def test(self):
        fn(ENGINE)
    return test


for _name, _fn in checks.BOUNDARY_CASES:
    setattr(TestBoundary, "test_" + _name, _make(_fn))


class TestHostile(unittest.TestCase):
    def test_hostile_inputs_hold(self):
        r = checks.hostile(ENGINE)
        self.assertTrue(r.ok, r.actual)


if __name__ == "__main__":
    unittest.main(verbosity=1)
