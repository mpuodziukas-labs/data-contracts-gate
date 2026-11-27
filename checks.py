"""Checks run against an engine module (dcg.py or a mutant copy). Standard library only.

Each check returns a Result. verify.py prints them; mutants.py counts which ones fail.
"""
import importlib.util
import os
import re
import subprocess
import sys
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import make_fixtures  # noqa: E402

Result = namedtuple("Result", "name ok expected actual")

NOW = make_fixtures.NOW
CHECK_NAMES = ("diff_fixtures", "data_fixtures", "hostile_inputs", "boundary")
SLOW_NAMES = ("cli", "test_run", "fixture_files")
ALL_CLASSES = ("column_removed", "column_renamed", "type_narrowed", "optional_to_required",
               "required_column_added", "enum_value_removed", "enum_introduced", "range_tightened",
               "key_changed", "optional_column_added", "type_widened", "required_relaxed",
               "enum_value_added", "enum_dropped", "range_loosened")
ALL_RULES = ("type", "required", "enum", "min", "max", "key", "stale")
NAN = float("nan")
INF = float("inf")


def load_engine(path=None):
    path = path or os.environ.get("DCG_ENGINE") or os.path.join(HERE, "dcg.py")
    spec = importlib.util.spec_from_file_location("engine_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(rel):
    with open(os.path.join(HERE, "fixtures", rel), encoding="utf-8") as f:
        return f.read()


def _table(rel):
    return [line.split("\t") for line in _read(rel).splitlines()]


def format_line(r):
    return "%s %s: expected %s; actual %s" % ("PASS" if r.ok else "FAIL", r.name, r.expected, r.actual)


def diff_summary(E, v1, v2):
    changes = E.diff(v1, v2)
    return changes, ",".join("%s@%s" % (c.cls, c.column) for c in changes)


def verdict(E, changes):
    if not changes:
        return "none"
    return "breaking" if any(E.SEVERITY[c.cls] for c in changes) else "compatible"


def diff_fixtures(E):
    rows = _table("diff_cases.tsv")
    bad = []
    covered = set()
    for name, p1, p2, want_verdict, want_changes in rows:
        try:
            changes, got = diff_summary(E, E.loads(_read(p1)), E.loads(_read(p2)))
        except Exception as exc:
            bad.append("%s(%s)" % (name, type(exc).__name__))
            continue
        want = "" if want_changes == "-" else want_changes
        if got != want or verdict(E, changes) != want_verdict:
            bad.append(name)
        covered.update(w.split("@")[0] for w in want.split(",") if w)
    missing = [c for c in ALL_CLASSES if c not in covered]
    ok = bool(rows) and not bad and not missing
    return Result("diff_fixtures", ok,
                  "every table row matches and all %d change classes appear" % len(ALL_CLASSES),
                  "%d/%d cases match, %d classes covered%s%s" % (
                      len(rows) - len(bad), len(rows), len(covered),
                      "; wrong: " + ",".join(bad) if bad else "",
                      "; missing: " + ",".join(missing) if missing else ""))


def run_rows(E, contract, rows, now=NOW):
    return sorted("%d:%s:%s" % (v.row, v.column, v.rule) for v in E.check_rows(contract, rows, now))


def data_fixtures(E):
    rows = _table("data_cases.tsv")
    bad = []
    rules = set()
    clean = 0
    for name, pc, pr, now, want in rows:
        try:
            got = run_rows(E, E.loads(_read(pc)), E.load_rows(_read(pr)), now)
        except Exception as exc:
            bad.append("%s(%s)" % (name, type(exc).__name__))
            continue
        want_list = [] if want == "-" else sorted(want.split(","))
        if got != want_list:
            bad.append(name)
        rules.update(w.split(":")[2] for w in want_list)
        clean += 1 if not want_list else 0
    missing = [r for r in ALL_RULES if r not in rules]
    ok = bool(rows) and not bad and not missing and clean > 0
    return Result("data_fixtures", ok,
                  "every row set gives exactly the planted violations; all %d rules planted" % len(ALL_RULES),
                  "%d/%d row sets match, %d rules planted, %d clean sets%s%s" % (
                      len(rows) - len(bad), len(rows), len(rules), clean,
                      "; wrong: " + ",".join(bad) if bad else "",
                      "; missing: " + ",".join(missing) if missing else ""))


# ---- helpers for hand-built contracts ----

def col(name, type_, required=True, **kw):
    d = {"name": name, "type": type_, "required": required}
    d.update(kw)
    return d


def mk(*cols):
    return {"name": "t", "columns": list(cols)}


def ts(seconds_ago):
    return make_fixtures._stamp(seconds_ago)


def data_contract():
    return mk(col("id", "int", key=True),
              col("q", "int", min=1, max=100),
              col("amt", "float", min=0.0, max=10000.0),
              col("st", "string", enum=["new", "active", "closed"]),
              col("ts", "date", max_staleness_seconds=3600))


def good_row(**over):
    row = {"id": 1, "q": 50, "amt": 5.0, "st": "new", "ts": ts(0)}
    row.update(over)
    return row


def one(E, **over):
    """Violations as row:column:rule for a single row built from a good row plus overrides."""
    row = good_row(**over)
    for k in [k for k, v in row.items() if v is DROP]:
        del row[k]
    return run_rows(E, data_contract(), [row])


DROP = object()


def kinds(E, old, new):
    return [(c.cls, c.column) for c in E.diff(old, new)]


def limit_pair(name, old, new):
    """Two contracts that differ in one limit of one column."""
    def make(v):
        kw = {} if v is None else {name: v}
        if name == "max_staleness_seconds":
            return mk(col("id", "int", key=True), col("c", "date", **kw))
        return mk(col("id", "int", key=True), col("c", "int", **kw))
    return make(old), make(new)


# ---- boundary cases: (name, fn(E)) each raises AssertionError on failure ----

def _eq(got, want):
    assert got == want, "got %r want %r" % (got, want)


def _case_data_limits():
    cases = []
    for label, c, lo_ok, lo_bad, hi_ok, hi_bad in (
            ("int", "q", 1, 0, 100, 101), ("float", "amt", 0.0, -0.01, 10000.0, 10000.01),
            ("float_int_literal", "amt", 0, -1, 10000, 10001)):
        cases.append(("data_%s_min_equal_passes" % label,
                      lambda E, c=c, v=lo_ok: _eq(one(E, **{c: v}), [])))
        cases.append(("data_%s_min_one_below_fails" % label,
                      lambda E, c=c, v=lo_bad: _eq(one(E, **{c: v}), ["1:%s:min" % c])))
        cases.append(("data_%s_max_equal_passes" % label,
                      lambda E, c=c, v=hi_ok: _eq(one(E, **{c: v}), [])))
        cases.append(("data_%s_max_one_above_fails" % label,
                      lambda E, c=c, v=hi_bad: _eq(one(E, **{c: v}), ["1:%s:max" % c])))
    return cases


def _key_column_limits(E):
    c = mk(col("id", "int", key=True, min=1, max=100))
    _eq(run_rows(E, c, [{"id": 1}, {"id": 100}]), [])
    _eq(run_rows(E, c, [{"id": 0}]), ["1:id:min"])
    _eq(run_rows(E, c, [{"id": 101}]), ["1:id:max"])


def _stale(E):
    _eq(one(E, ts=ts(3600)), [])
    _eq(one(E, ts=ts(3599)), [])
    _eq(one(E, ts=ts(3601)), ["1:ts:stale"])
    _eq(one(E, ts=ts(0)), [])


def _enum_each(value):
    return lambda E: _eq(one(E, st=value), [])


def _enum_outside(E):
    for v in ("archived", "NEW", "", "new "):
        _eq(one(E, st=v), ["1:st:enum"])


def _key_dup(E):
    c = data_contract()
    _eq(run_rows(E, c, [good_row(id=1), good_row(id=2)]), [])
    _eq(run_rows(E, c, [good_row(id=1), good_row(id=2), good_row(id=1)]), ["3:id:key"])


def _composite_key(E):
    c = mk(col("a", "int", key=True), col("b", "string", key=True))
    _eq(run_rows(E, c, [{"a": 1, "b": "x"}, {"a": 1, "b": "y"}, {"a": 2, "b": "x"}]), [])
    _eq(run_rows(E, c, [{"a": 1, "b": "x"}, {"a": 1, "b": "x"}]), ["2:a+b:key"])


def _bool_not_number(E):
    _eq(one(E, q=True), ["1:q:type"])
    _eq(one(E, amt=False), ["1:amt:type"])
    _eq(one(E, id=True), ["1:id:type"])


def _nonfinite_value(E):
    for v in (NAN, INF, -INF):
        _eq(one(E, amt=v), ["1:amt:type"])


def _int_vs_float(E):
    _eq(one(E, q=5.0), ["1:q:type"])
    _eq(one(E, amt=5), [])


def _required_vs_null(E):
    _eq(one(E, q=None), ["1:q:required"])
    _eq(one(E, q=DROP), ["1:q:required"])
    c = mk(col("id", "int", key=True), col("n", "string", required=False))
    _eq(run_rows(E, c, [{"id": 1}, {"id": 2, "n": None}, {"id": 3, "n": "x"}]), [])
    _eq(run_rows(E, c, [{"id": 1, "n": 5}]), ["1:n:type"])


def _date_forms(E):
    c = mk(col("id", "int", key=True), col("d", "date"))
    _eq(run_rows(E, c, [{"id": 1, "d": "2026-02-28"}, {"id": 2, "d": "2024-02-29"}]), [])
    for bad in ("2026-02-29", "2026-13-01", "2026-00-10", "2026-01-01T24:00:00Z", "2026-01-01T00:60:00Z", "2026-01-01T00:00:60Z",
                "2026-1-1", "2026-01-01T00:00:00", "20260101", " 2026-01-01", "2026-01-01\n",
                "\u0662026-01-01", 20260101, None):
        want = ["1:d:required"] if bad is None else ["1:d:type"]
        _eq(run_rows(E, c, [{"id": 1, "d": bad}]), want)


def _future_value(E):
    _eq(one(E, ts=ts(-86400)), [])


def _now_fixed(E):
    c = data_contract()
    row = good_row(ts="2026-06-01T11:00:00Z")
    _eq(run_rows(E, c, [row], "2026-06-01T12:00:00Z"), [])
    _eq(run_rows(E, c, [row], "2026-06-01T12:00:01Z"), ["1:ts:stale"])
    _eq(run_rows(E, c, [row], "2026-06-01T11:59:59Z"), [])


def _diff_limit_cases():
    cases = []
    for name, tag in (("min", "min"), ("max", "max"), ("max_staleness_seconds", "stale")):
        tight, loose = (2, 1) if name == "min" else (99, 100)
        if name == "max_staleness_seconds":
            tight, loose = 3599, 3600
        # tight is the stricter value, loose the looser one, for this limit
        cases.append(("diff_%s_one_step_tighter_breaks" % tag,
                      lambda E, n=name, a=loose, b=tight: _eq(kinds(E, *limit_pair(n, a, b)),
                                                          [("range_tightened", "c")])))
        cases.append(("diff_%s_one_step_looser_compatible" % tag,
                      lambda E, n=name, a=tight, b=loose: _eq(kinds(E, *limit_pair(n, a, b)),
                                                          [("range_loosened", "c")])))
        cases.append(("diff_%s_equal_is_no_change" % tag,
                      lambda E, n=name, a=loose: _eq(kinds(E, *limit_pair(n, a, a)), [])))
        cases.append(("diff_%s_none_to_set_tightens" % tag,
                      lambda E, n=name, a=loose: _eq(kinds(E, *limit_pair(n, None, a)),
                                                 [("range_tightened", "c")])))
        cases.append(("diff_%s_set_to_none_loosens" % tag,
                      lambda E, n=name, a=loose: _eq(kinds(E, *limit_pair(n, a, None)),
                                                 [("range_loosened", "c")])))
        cases.append(("diff_%s_both_none_is_no_change" % tag,
                      lambda E, n=name: _eq(kinds(E, *limit_pair(n, None, None)), [])))
    return cases


def _diff_type_matrix(E):
    types = ("string", "int", "float", "bool", "date")
    for a in types:
        for b in types:
            old = mk(col("c", a))
            new = mk(col("c", b))
            got = kinds(E, old, new)
            if a == b:
                _eq(got, [])
            elif (a, b) == ("int", "float"):
                _eq(got, [("type_widened", "c")])
            else:
                _eq(got, [("type_narrowed", "c")])


def _diff_enum_each(E):
    old = mk(col("c", "string", enum=["a", "b", "c"]))
    for gone in ("a", "b", "c"):
        new = mk(col("c", "string", enum=[x for x in "abc" if x != gone]))
        _eq(kinds(E, old, new), [("enum_value_removed", "c")])
        _eq(kinds(E, new, old), [("enum_value_added", "c")])
    _eq(kinds(E, old, mk(col("c", "string", enum=["c", "b", "a"]))), [])


def _diff_key_variants(E):
    a = mk(col("id", "int", key=True), col("t", "date"))
    b = mk(col("id", "int", key=True), col("t", "date", key=True))
    c = mk(col("id", "int"), col("t", "date", key=True))
    _eq(kinds(E, a, b), [("key_changed", "*")])
    _eq(kinds(E, a, c), [("key_changed", "*")])
    _eq(kinds(E, a, a), [])


def _diff_rename_needs_identical_definition(E):
    old = mk(col("id", "int", key=True), col("a", "string"))
    _eq(kinds(E, old, mk(col("id", "int", key=True), col("b", "string"))), [("column_renamed", "a")])
    _eq(kinds(E, old, mk(col("id", "int", key=True), col("b", "int"))),
        [("column_removed", "a"), ("required_column_added", "b")])
    ren = mk(col("k", "int", key=True), col("a", "string"))
    _eq(kinds(E, old, ren), [("column_renamed", "id")])


def _diff_order_is_stable(E):
    old = mk(col("id", "int", key=True), col("a", "string"), col("b", "string"))
    new = mk(col("id", "int", key=True), col("z", "string", required=False), col("b", "string", required=False))
    got = kinds(E, old, new)
    _eq(got, [("column_removed", "a"), ("required_relaxed", "b"), ("optional_column_added", "z")])


def _diff_validates_inputs(E):
    ok = mk(col("c", "int"))
    for bad in (None, [], "x", {"name": "t"}):
        for pair in ((bad, ok), (ok, bad)):
            try:
                E.diff(*pair)
            except ValueError:
                continue
            raise AssertionError("diff accepted %r" % (bad,))


def _build_boundary():
    cases = _case_data_limits()
    cases += [("data_key_column_limits", _key_column_limits),
              ("data_staleness_at_limit_passes_one_second_over_fails", _stale),
              ("data_enum_value_new_passes", _enum_each("new")),
              ("data_enum_value_active_passes", _enum_each("active")),
              ("data_enum_value_closed_passes", _enum_each("closed")),
              ("data_enum_outside_values_fail", _enum_outside),
              ("data_key_duplicate_second_row_fails", _key_dup),
              ("data_composite_key", _composite_key),
              ("data_bool_is_not_a_number", _bool_not_number),
              ("data_non_finite_float_fails", _nonfinite_value),
              ("data_int_float_distinction", _int_vs_float),
              ("data_required_null_and_missing", _required_vs_null),
              ("data_date_forms", _date_forms),
              ("data_future_value_is_not_stale", _future_value),
              ("data_reference_time_is_the_argument", _now_fixed)]
    cases += _diff_limit_cases()
    cases += [("diff_type_matrix", _diff_type_matrix),
              ("diff_enum_each_value", _diff_enum_each),
              ("diff_key_variants", _diff_key_variants),
              ("diff_rename_needs_identical_definition", _diff_rename_needs_identical_definition),
              ("diff_output_order", _diff_order_is_stable),
              ("diff_validates_both_inputs", _diff_validates_inputs)]
    return cases


BOUNDARY_CASES = _build_boundary()


def boundary(E):
    failed = []
    for name, fn in BOUNDARY_CASES:
        try:
            fn(E)
        except Exception as exc:
            failed.append("%s(%s)" % (name, type(exc).__name__))
    total = len(BOUNDARY_CASES)
    return Result("boundary", total > 0 and not failed,
                  "every exact-limit case holds",
                  "%d/%d pass%s" % (total - len(failed), total,
                                    "; failed: " + ",".join(failed) if failed else ""))


# ---- hostile inputs ----
# raised: the call must raise ValueError (never another exception, never a quiet pass)

def _bad_contract(E, obj):
    E.validate_contract(obj)


def _bad_col(**kw):
    c = {"name": "c", "type": "int", "required": True}
    c.update(kw)
    return mk(c)


def _raises_cases():
    cases = [
        ("contract_none", lambda E: _bad_contract(E, None)),
        ("contract_list", lambda E: _bad_contract(E, [])),
        ("contract_string", lambda E: _bad_contract(E, "x")),
        ("contract_no_columns", lambda E: _bad_contract(E, {"name": "t"})),
        ("contract_extra_key", lambda E: _bad_contract(E, {"name": "t", "columns": [], "x": 1})),
        ("contract_columns_not_list", lambda E: _bad_contract(E, {"name": "t", "columns": {}})),
        ("contract_columns_empty", lambda E: _bad_contract(E, {"name": "t", "columns": []})),
        ("contract_column_not_object", lambda E: _bad_contract(E, {"name": "t", "columns": [None]})),
        ("contract_name_not_string", lambda E: _bad_contract(E, {"name": 5, "columns": [col("c", "int")]})),
        ("contract_name_non_ascii", lambda E: _bad_contract(E, {"name": "caf\u00e9", "columns": [col("c", "int")]})),
        ("column_name_empty", lambda E: _bad_contract(E, mk(col("", "int")))),
        ("column_name_non_ascii", lambda E: _bad_contract(E, mk(col("caf\u00e9", "int")))),
        ("column_name_not_string", lambda E: _bad_contract(E, mk(col(7, "int")))),
        ("column_name_duplicate", lambda E: _bad_contract(E, mk(col("c", "int"), col("c", "string")))),
        ("column_unknown_type", lambda E: _bad_contract(E, mk(col("c", "decimal")))),
        ("column_type_not_string", lambda E: _bad_contract(E, mk(col("c", None)))),
        ("column_required_missing", lambda E: _bad_contract(E, mk({"name": "c", "type": "int"}))),
        ("column_required_not_bool", lambda E: _bad_contract(E, mk(col("c", "int", required=1)))),
        ("column_unknown_key", lambda E: _bad_contract(E, _bad_col(max_len=3))),
        ("enum_empty", lambda E: _bad_contract(E, _bad_col(enum=[]))),
        ("enum_not_list", lambda E: _bad_contract(E, _bad_col(enum="ab"))),
        ("enum_duplicate", lambda E: _bad_contract(E, _bad_col(enum=[1, 1]))),
        ("enum_bool_in_int", lambda E: _bad_contract(E, _bad_col(enum=[1, True]))),
        ("enum_wrong_type", lambda E: _bad_contract(E, _bad_col(enum=["a"]))),
        ("enum_on_bool", lambda E: _bad_contract(E, _bad_col(type="bool", enum=[True]))),
        ("enum_on_float", lambda E: _bad_contract(E, _bad_col(type="float", enum=[1.5]))),
        ("min_bool", lambda E: _bad_contract(E, _bad_col(min=True))),
        ("min_nan", lambda E: _bad_contract(E, _bad_col(type="float", min=NAN))),
        ("max_inf", lambda E: _bad_contract(E, _bad_col(type="float", max=INF))),
        ("min_string", lambda E: _bad_contract(E, _bad_col(min="1"))),
        ("min_float_on_int", lambda E: _bad_contract(E, _bad_col(min=1.5))),
        ("min_on_string_column", lambda E: _bad_contract(E, _bad_col(type="string", min=1))),
        ("min_above_max", lambda E: _bad_contract(E, _bad_col(min=5, max=4))),
        ("key_not_bool", lambda E: _bad_contract(E, _bad_col(key=1))),
        ("key_not_required", lambda E: _bad_contract(E, mk(col("c", "int", required=False, key=True)))),
        ("key_on_float", lambda E: _bad_contract(E, _bad_col(type="float", key=True))),
        ("key_on_bool", lambda E: _bad_contract(E, _bad_col(type="bool", key=True))),
        ("staleness_on_int", lambda E: _bad_contract(E, _bad_col(max_staleness_seconds=5))),
        ("staleness_negative", lambda E: _bad_contract(E, _bad_col(type="date", max_staleness_seconds=-1))),
        ("staleness_bool", lambda E: _bad_contract(E, _bad_col(type="date", max_staleness_seconds=True))),
        ("staleness_float", lambda E: _bad_contract(E, _bad_col(type="date", max_staleness_seconds=1.5))),
        ("contract_json_empty", lambda E: E.loads("")),
        ("contract_json_blank", lambda E: E.loads("  \n")),
        ("contract_json_nan", lambda E: E.loads('{"min": NaN}')),
        ("contract_json_infinity", lambda E: E.loads('{"min": Infinity}')),
        ("contract_json_neg_infinity", lambda E: E.loads('{"min": -Infinity}')),
        ("contract_json_duplicate_key", lambda E: E.loads('{"a": 1, "a": 2}')),
        ("contract_json_garbage", lambda E: E.loads("{not json")),
        ("contract_json_not_text", lambda E: E.loads(None)),
        ("contract_json_overflow_float", lambda E: _bad_contract(E, E.loads(
            '{"name": "t", "columns": [{"name": "c", "type": "float", "required": true, "max": 1e999}]}'))),
        ("contract_json_deep_nesting", lambda E: E.loads("[" * 100000)),
        ("rows_file_empty", lambda E: E.load_rows("")),
        ("rows_file_only_newline", lambda E: E.load_rows("\n")),
        ("rows_file_blank_line", lambda E: E.load_rows('{"a": 1}\n\n{"a": 2}\n')),
        ("rows_file_not_object", lambda E: E.load_rows("[1, 2]\n")),
        ("rows_file_null_line", lambda E: E.load_rows("null\n")),
        ("rows_file_nan", lambda E: E.load_rows('{"a": NaN}\n')),
        ("rows_file_duplicate_key", lambda E: E.load_rows('{"a": 1, "a": 2}\n')),
        ("rows_file_not_text", lambda E: E.load_rows(None)),
        ("rows_none", lambda E: E.check_rows(data_contract(), None, NOW)),
        ("rows_dict", lambda E: E.check_rows(data_contract(), {"id": 1}, NOW)),
        ("rows_string", lambda E: E.check_rows(data_contract(), "x", NOW)),
        ("rows_empty_list", lambda E: E.check_rows(data_contract(), [], NOW)),
        ("row_none", lambda E: E.check_rows(data_contract(), [None], NOW)),
        ("row_list", lambda E: E.check_rows(data_contract(), [[1]], NOW)),
        ("row_int", lambda E: E.check_rows(data_contract(), [5], NOW)),
        ("check_bad_contract", lambda E: E.check_rows({"name": "t"}, [{"id": 1}], NOW)),
        ("now_none", lambda E: E.check_rows(data_contract(), [good_row()], None)),
        ("now_int", lambda E: E.check_rows(data_contract(), [good_row()], 1780315200)),
        ("now_garbage", lambda E: E.check_rows(data_contract(), [good_row()], "yesterday")),
        ("now_non_ascii_digit", lambda E: E.check_rows(data_contract(), [good_row()], "\u0662026-06-01")),
        ("now_impossible_date", lambda E: E.check_rows(data_contract(), [good_row()], "2026-02-30")),
        ("now_empty", lambda E: E.check_rows(data_contract(), [good_row()], "")),
    ]
    return cases


def _reported_cases():
    """Bad values inside rows: a violation is reported, the call does not raise or pass."""
    c = data_contract()
    return [
        ("value_nan", lambda E: one(E, amt=NAN), ["1:amt:type"]),
        ("value_inf", lambda E: one(E, amt=INF), ["1:amt:type"]),
        ("value_bool_for_int", lambda E: one(E, q=True), ["1:q:type"]),
        ("value_bool_for_float", lambda E: one(E, amt=True), ["1:amt:type"]),
        ("value_string_for_int", lambda E: one(E, q="5"), ["1:q:type"]),
        ("value_list_for_string", lambda E: one(E, st=["new"]), ["1:st:type"]),
        ("value_dict_for_int", lambda E: one(E, q={"a": 1}), ["1:q:type"]),
        ("value_non_ascii_enum", lambda E: one(E, st="n\u00e9w"), ["1:st:enum"]),
        ("value_huge_int", lambda E: one(E, q=10 ** 400), ["1:q:max"]),
        ("value_null_key", lambda E: one(E, id=None), ["1:id:required"]),
        ("value_bad_date_object", lambda E: one(E, ts=ts(0).encode("ascii")), ["1:ts:type"]),
        ("rows_all_wrong_shape_keys", lambda E: run_rows(E, c, [{"zzz": 1}]),
         ["1:amt:required", "1:id:required", "1:q:required", "1:st:required", "1:ts:required"]),
    ]


def hostile(E):
    raised = _raises_cases()
    reported = _reported_cases()
    failed = []
    for name, fn in raised:
        try:
            fn(E)
        except ValueError:
            continue
        except BaseException as exc:
            failed.append("%s(%s)" % (name, type(exc).__name__))
            continue
        failed.append("%s(no error)" % name)
    for name, fn, want in reported:
        try:
            got = fn(E)
        except BaseException as exc:
            failed.append("%s(%s)" % (name, type(exc).__name__))
            continue
        if sorted(got) != sorted(want):
            failed.append("%s(%s)" % (name, ",".join(got) or "passed"))
    total = len(raised) + len(reported)
    return Result("hostile_inputs", not failed,
                  "%d hostile inputs each raise ValueError or are reported" % total,
                  "%d/%d hold%s" % (total - len(failed), total,
                                    "; failed: " + ",".join(failed) if failed else ""))


def run_all(E):
    return [diff_fixtures(E), data_fixtures(E), hostile(E), boundary(E)]


def failing_names(E):
    try:
        return [r.name for r in run_all(E) if not r.ok]
    except Exception as exc:  # an engine that cannot load or crashes fails every check
        return list(CHECK_NAMES) + ["error:%s" % type(exc).__name__]


# ---- subprocess checks ----

def run_tests(test_path, engine_path):
    """Run a unittest file in a child process; zero tests run is a failure."""
    env = dict(os.environ)
    env["DCG_ENGINE"] = engine_path
    p = subprocess.run([sys.executable, "-I", test_path], capture_output=True, text=True,
                       timeout=300, env=env)
    m = re.search(r"^Ran ([0-9]+) tests?", p.stderr, re.M)
    n = int(m.group(1)) if m else 0
    ok = p.returncode == 0 and n > 0
    return Result("test_run", ok, "tests exit 0 and the count of tests run is above 0",
                  "%d tests run, exit %d" % (n, p.returncode))


def test_files():
    """Every tests/test_*.py that takes the engine from DCG_ENGINE. test_spec.py is left out:
    it runs verify.py itself and always tests the real dcg.py."""
    tests_dir = os.path.join(HERE, "tests")
    return [os.path.join(tests_dir, f) for f in sorted(os.listdir(tests_dir))
            if f.startswith("test_") and f.endswith(".py") and f != "test_spec.py"]


def run_all_tests(engine_path):
    """Run every test file; the check fails if any file fails or runs zero tests."""
    paths = test_files()
    parts = [run_tests(p, engine_path) for p in paths]
    bad = [os.path.basename(p) for p, r in zip(paths, parts) if not r.ok]
    total = sum(int(r.actual.split(" ")[0]) for r in parts)
    return Result("test_run", bool(paths) and not bad,
                  "every test file exits 0 and runs more than 0 tests",
                  "%d tests run in %d files%s" % (total, len(paths),
                                                  "; failed: " + ",".join(bad) if bad else ""))


def _cli(engine_path, *args):
    p = subprocess.run([sys.executable, "-I", engine_path] + list(args), capture_output=True,
                       text=True, timeout=120, cwd=HERE)
    return p.returncode, p.stdout + p.stderr


def cli_check(engine_path):
    fx = os.path.join(HERE, "fixtures")
    base = os.path.join(fx, "contracts", "base.json")

    def c(name):
        return os.path.join(fx, "contracts", name + ".json")

    def r(name):
        return os.path.join(fx, "rows", name + ".jsonl")

    now = ["--now", NOW]
    plan = [
        ("no_args", [], 2), ("bogus_flag", ["--bogus"], 2), ("diff_one_file", ["diff", base], 2),
        ("diff_three_files", ["diff", base, base, base], 2), ("check_no_now", ["check", base, r("good")], 2),
        ("check_wrong_flag", ["check", base, r("good"), "--when", NOW], 2),
        ("diff_identical", ["diff", base, c("identical")], 0),
        ("diff_compatible", ["diff", base, c("optional_column_added")], 0),
        ("diff_breaking", ["diff", base, c("column_removed")], 1),
        ("diff_mixed", ["diff", base, c("mixed_breaking_and_compatible")], 1),
        ("check_good", ["check", base, r("good")] + now, 0),
        ("check_bad", ["check", base, r("bad_enum")] + now, 1),
        ("check_empty_rows", ["check", base, r("empty")] + now, 1),
        ("check_missing_file", ["check", base, r("nope")] + now, 1),
        ("check_bad_now", ["check", base, r("good"), "--now", "soon"], 1),
        ("diff_missing_file", ["diff", base, c("nope")], 1),
    ]
    bad = []
    for name, args, want in plan:
        rc, out = _cli(engine_path, *args)
        if rc != want or "Traceback" in out:
            bad.append("%s(exit %d)" % (name, rc))
    rc, out = _cli(engine_path, "diff", base, c("mixed_breaking_and_compatible"))
    lines = [x for x in out.splitlines() if x.startswith(("BREAKING", "compatible"))]
    if len(lines) != 2:
        bad.append("one_line_per_change(%d)" % len(lines))
    return Result("cli", not bad, "exit codes 0, 1 and 2 as specified, no traceback, one line per change",
                  "%d/%d cases hold%s" % (len(plan) + 1 - len(bad), len(plan) + 1,
                                          "; failed: " + ",".join(bad) if bad else ""))


def fixture_files_check():
    built = make_fixtures.build()
    bad = []
    for rel, text in built.items():
        path = os.path.join(HERE, rel)
        try:
            with open(path, encoding="utf-8") as f:
                if f.read() != text:
                    bad.append(rel)
        except OSError:
            bad.append(rel)
    on_disk = []
    for base, _, files in os.walk(os.path.join(HERE, "fixtures")):
        for f in files:
            on_disk.append(os.path.relpath(os.path.join(base, f), HERE))
    extra = sorted(set(on_disk) - set(built))
    ok = bool(built) and not bad and not extra
    return Result("fixture_files", ok, "files on disk equal the seeded generator output",
                  "%d/%d files match, %d extra%s" % (len(built) - len(bad), len(built), len(extra),
                                                    "; wrong: " + ",".join(bad + extra) if (bad or extra) else ""))


# ---- every check verify.py runs ----

def run_slow(engine_path):
    """The checks that start child processes or read files: cli, test run, fixture files."""
    return [cli_check(engine_path), run_all_tests(engine_path), fixture_files_check()]


def run_everything(engine_path):
    return run_all(load_engine(engine_path)) + run_slow(engine_path)


USAGE = "usage: checks.py (takes no arguments; set DCG_ENGINE to check another engine file)"


def main(argv):
    if argv:
        print(USAGE)
        return 2
    path = os.environ.get("DCG_ENGINE") or os.path.join(HERE, "dcg.py")
    results = run_everything(path)
    for r in results:
        print(format_line(r))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
