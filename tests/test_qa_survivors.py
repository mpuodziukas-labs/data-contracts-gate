"""Adversarial QA tests: each case pins behaviour that a weakened engine copy kept passing
under the 62-mutant check. Every test passes on dcg.py; the mutant it targets is named.

Run: /usr/bin/python3 -I tests/test_qa_survivors.py
Set DCG_ENGINE to a file path to test a different engine copy.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checks  # noqa: E402
from checks import col, mk  # noqa: E402

ENGINE_PATH = os.environ.get("DCG_ENGINE") or os.path.join(ROOT, "dcg.py")
E = checks.load_engine(ENGINE_PATH)
K = col("id", "int", key=True)


def kinds(old, new):
    return [(c.cls, c.column) for c in E.diff(old, new)]


def raises(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return True
    return False


class TestContractValidation(unittest.TestCase):
    def test_min_equal_to_max_is_a_valid_contract(self):  # qa_min_eq_max_rejected
        self.assertEqual(E.validate_contract(mk(col("c", "int", min=5, max=5)))["name"], "t")

    def test_name_with_trailing_newline_rejected(self):  # qa_name_re_dollar
        self.assertTrue(raises(E.validate_contract, mk(col("c\n", "int"))))
        self.assertTrue(raises(E.validate_contract, {"name": "t\n", "columns": [col("c", "int")]}))

    def test_name_starting_with_digit_rejected(self):  # qa_name_may_start_digit
        self.assertTrue(raises(E.validate_contract, mk(col("1a", "int"))))

    def test_zero_staleness_is_valid_and_exact(self):  # qa_staleness_zero_rejected
        c = mk(col("d", "date", max_staleness_seconds=0))
        E.validate_contract(c)
        now = "2026-06-01T12:00:00Z"
        self.assertEqual(checks.run_rows(E, c, [{"d": "2026-06-01T12:00:00Z"}], now), [])
        self.assertEqual(checks.run_rows(E, c, [{"d": "2026-06-01T11:59:59Z"}], now), ["1:d:stale"])

    def test_contract_with_extra_top_level_key_rejected(self):  # qa_extra_contract_key_allowed
        self.assertTrue(raises(E.validate_contract, {"name": "t", "columns": [col("c", "int")], "x": 1}))


class TestDiffRenameIdentity(unittest.TestCase):
    """A rename needs every attribute equal; each attribute is pinned separately."""

    def test_key_flag_part_of_identity(self):  # qa_attrs_drop_key
        old = mk(col("id", "int", key=True), col("a", "int"))
        new = mk(col("id", "int", key=True), col("b", "int", key=True))
        self.assertEqual(kinds(old, new), [("column_removed", "a"), ("required_column_added", "b"),
                                           ("key_changed", "*")])

    def test_staleness_part_of_identity(self):  # qa_attrs_drop_staleness
        old = mk(K, col("d", "date", max_staleness_seconds=3600))
        new = mk(K, col("e", "date", max_staleness_seconds=60))
        self.assertEqual(kinds(old, new), [("column_removed", "d"), ("required_column_added", "e")])

    def test_min_part_of_identity(self):  # qa_attrs_drop_min
        old = mk(K, col("a", "int", min=1))
        new = mk(K, col("b", "int", min=2))
        self.assertEqual(kinds(old, new), [("column_removed", "a"), ("required_column_added", "b")])

    def test_enum_part_of_identity(self):  # qa_attrs_drop_enum
        old = mk(K, col("a", "string", enum=["x"]))
        new = mk(K, col("b", "string", enum=["y"]))
        self.assertEqual(kinds(old, new), [("column_removed", "a"), ("required_column_added", "b")])

    def test_one_added_column_absorbs_one_removed_column_only(self):  # qa_rename_not_exclusive
        old = mk(K, col("x", "string"), col("y", "string"))
        new = mk(K, col("p", "string"))
        self.assertEqual(kinds(old, new), [("column_renamed", "x"), ("column_removed", "y")])


class TestRowRules(unittest.TestCase):
    def test_key_duplicate_names_the_first_row(self):  # qa_key_detail_wrong_row
        c = mk(col("i", "int", key=True))
        out = E.check_rows(c, [{"i": 8}, {"i": 7}, {"i": 7}, {"i": 7}], checks.NOW)
        self.assertEqual([(v.row, v.rule, v.detail) for v in out],
                         [(3, "key", "same key as row 2"), (4, "key", "same key as row 2")])

    def test_badly_typed_key_is_a_type_error_not_a_duplicate(self):  # qa_key_dedupe_no_type_gate
        c = mk(col("i", "int", key=True))
        self.assertEqual(checks.run_rows(E, c, [{"i": "a"}, {"i": "a"}]), ["1:i:type", "2:i:type"])

    def test_bool_column_rejects_int(self):  # qa_bool_col_accepts_int
        c = mk(col("b", "bool"))
        self.assertEqual(checks.run_rows(E, c, [{"b": True}, {"b": False}]), [])
        self.assertEqual(checks.run_rows(E, c, [{"b": 1}]), ["1:b:type"])
        self.assertEqual(checks.run_rows(E, c, [{"b": 0}]), ["1:b:type"])

    def test_float_column_rejects_string(self):  # qa_float_col_accepts_str
        c = mk(col("f", "float"))
        self.assertEqual(checks.run_rows(E, c, [{"f": "1.5"}]), ["1:f:type"])

    def test_stale_detail_reports_age_and_limit(self):  # qa_stale_detail_wrong
        c = checks.data_contract()
        out = E.check_rows(c, [checks.good_row(ts=checks.ts(3601))], checks.NOW)
        self.assertEqual([v.detail for v in out], ["3601 seconds old, limit 3600"])


class TestCommandLineOutput(unittest.TestCase):
    base = os.path.join(ROOT, "fixtures", "contracts", "base.json")
    mixed = os.path.join(ROOT, "fixtures", "contracts", "mixed_breaking_and_compatible.json")

    def test_labels_and_summary(self):  # qa_label_swapped, qa_summary_counts_swapped
        rc, out = checks._cli(ENGINE_PATH, "diff", self.base, self.mixed)
        self.assertEqual(rc, 1)
        lines = out.splitlines()
        self.assertIn("BREAKING column_removed note: column no longer present", lines)
        self.assertIn("compatible optional_column_added region: new optional column", lines)
        self.assertEqual(lines[-1], "diff: 1 breaking, 1 compatible")

    def test_summary_counts_are_not_symmetric(self):  # qa_summary_counts_swapped
        with open(self.base, encoding="utf-8") as f:
            contract = checks.make_fixtures.json.loads(f.read())
        contract["columns"] = [c for c in contract["columns"] if c["name"] not in ("note", "shipped")]
        d = os.path.join(ROOT, ".tmp", "qa")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "two_removed.json")
        with open(path, "w") as f:
            f.write(checks.make_fixtures.json.dumps(contract))
        rc, out = checks._cli(ENGINE_PATH, "diff", self.base, path)
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines()[-1], "diff: 2 breaking, 0 compatible")

    def test_check_summary_line(self):
        rc, out = checks._cli(ENGINE_PATH, "check", self.base,
                              os.path.join(ROOT, "fixtures", "rows", "bad_enum.jsonl"), "--now", checks.NOW)
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines()[-1], "check: 2 violations in 6 rows")


class TestUsage(unittest.TestCase):
    def test_every_script_with_an_unknown_argument_prints_usage_and_exits_2(self):
        scripts = ["dcg.py", "verify.py", "make_fixtures.py", "checks.py", "mutants.py"]
        scripts += ["tests/" + f for f in sorted(os.listdir(os.path.join(ROOT, "tests"))) if f.startswith("test_")]
        self.assertGreater(len(scripts), 7)
        for script in scripts:
            rc, out = checks._cli(os.path.join(ROOT, script), "--bogus")
            self.assertEqual(rc, 2, (script, rc, out))
            self.assertIn("usage", out.lower(), script)


class TestValueText(unittest.TestCase):
    def test_non_finite_float_says_so(self):
        c = mk(col("f", "float"))
        for v, shown in ((checks.NAN, "nan"), (checks.INF, "inf"), (-checks.INF, "-inf")):
            out = E.check_rows(c, [{"f": v}], checks.NOW)
            self.assertEqual([x.detail for x in out], ["expected a finite float, got %s" % shown])

    def test_wrong_kind_keeps_the_type_names(self):
        c = mk(col("f", "float"))
        out = E.check_rows(c, [{"f": "1.5"}], checks.NOW)
        self.assertEqual([x.detail for x in out], ["expected float, got str"])


class TestLimitSize(unittest.TestCase):
    def test_oversized_or_non_finite_limits_are_rejected_for_every_column_type(self):
        for typ in ("int", "float"):
            for key in ("min", "max"):
                for v in (10 ** 400, -10 ** 400, checks.INF, -checks.INF, checks.NAN):
                    if typ == "int" and type(v) is float:
                        continue
                    self.assertTrue(raises(E.validate_contract, mk(col("c", typ, **{key: v}))), (typ, key, v))

    def test_large_but_finite_limits_are_accepted(self):
        E.validate_contract(mk(col("c", "int", min=-10 ** 18, max=10 ** 18)))
        E.validate_contract(mk(col("c", "float", min=-1e300, max=1e300)))


class TestLabels(unittest.TestCase):
    def test_every_class_prints_its_own_label(self):
        for cls in checks.ALL_CLASSES:
            line = E.format_change(E.Change(cls, "c", "d"))
            want = "BREAKING" if cls in checks.make_fixtures.BREAKING else "compatible"
            self.assertEqual(line, "%s %s c: d" % (want, cls))

    def test_identical_contracts_print_no_changes(self):
        rc, out = checks._cli(ENGINE_PATH, "diff", TestCommandLineOutput.base, TestCommandLineOutput.base)
        self.assertEqual((rc, out.splitlines()), (0, ["diff: no changes"]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
