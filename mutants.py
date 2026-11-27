"""Mutation self-check. Weakened copies of dcg.py are written under .tmp/ (overwritten each run)."""
import os
import sys
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import checks  # noqa: E402

BREAKING = ("column_removed", "column_renamed", "type_narrowed", "optional_to_required",
            "required_column_added", "enum_value_removed", "enum_introduced", "range_tightened",
            "key_changed")

# name, exact text to replace, replacement, check that must fail
MUTANTS = []

# 1. each breaking class treated as compatible
for _c in BREAKING:
    MUTANTS.append(("severity_" + _c, '"%s": True,' % _c, '"%s": False,' % _c, "diff_fixtures"))

# 2. each numeric limit of the diff, wrong operator in both directions
for _tag, _fn, _t_old, _t_ex, _t_step, _l_old, _l_ex, _l_step in (
        ("min", "min", "new > old", "new >= old", "new > old + 1", "new < old", "new <= old", "new < old - 1"),
        ("max", "max", "new < old", "new <= old", "new < old - 1", "new > old", "new >= old", "new > old + 1"),
        ("stale", "stale", "new < old", "new <= old", "new < old - 1", "new > old", "new >= old", "new > old + 1")):
    _t = "return %%s  # %s_tighter" % _fn
    _l = "return %%s  # %s_looser" % _fn
    MUTANTS += [
        ("diff_%s_tighter_exclusive" % _tag, _t % _t_old, _t % _t_ex, "boundary"),
        ("diff_%s_tighter_one_step" % _tag, _t % _t_old, _t % _t_step, "boundary"),
        ("diff_%s_looser_exclusive" % _tag, _l % _l_old, _l % _l_ex, "boundary"),
        ("diff_%s_looser_one_step" % _tag, _l % _l_old, _l % _l_step, "boundary"),
    ]

# 3. each data rule switched off
MUTANTS += [
    ("rule_off_required", 'if col["required"]:\n                    out.append(Violation(',
     'if False:\n                    out.append(Violation(', "data_fixtures"),
    ("rule_off_type", "if msg:", "if False:", "data_fixtures"),
    ("rule_off_enum", 'if "enum" in col and v not in col["enum"]:', "if False:", "data_fixtures"),
    ("rule_off_min", 'if "min" in col and v < col["min"]:', "if False:", "data_fixtures"),
    ("rule_off_max", 'if "max" in col and v > col["max"]:', "if False:", "data_fixtures"),
    ("rule_off_key", "if vals in seen:", "if False:", "data_fixtures"),
    ("rule_off_stale", 'if age > col["max_staleness_seconds"]:', "if False:", "data_fixtures"),
]

# 4. each data boundary, wrong operator in both directions
MUTANTS += [
    ("data_min_exclusive", 'v < col["min"]:', 'v <= col["min"]:', "boundary"),
    ("data_min_one_step_loose", 'v < col["min"]:', 'v < col["min"] - 1:', "boundary"),
    ("data_max_exclusive", 'v > col["max"]:', 'v >= col["max"]:', "boundary"),
    ("data_max_one_step_loose", 'v > col["max"]:', 'v > col["max"] + 1:', "boundary"),
    ("data_stale_exclusive", 'age > col["max_staleness_seconds"]:', 'age >= col["max_staleness_seconds"]:',
     "boundary"),
    ("data_stale_one_step_loose", 'age > col["max_staleness_seconds"]:',
     'age > col["max_staleness_seconds"] + 1:', "boundary"),
]

# 5. one enum value dropped from the data check, one per value
for _v in ("new", "active", "closed"):
    MUTANTS.append(("data_enum_drops_" + _v, 'v not in col["enum"]',
                    'v not in [x for x in col["enum"] if x != "%s"]' % _v, "data_fixtures"))

# 6. input checks removed
MUTANTS += [
    ("bool_counts_as_int", "ok = type(v) is int", "ok = isinstance(v, int)", "hostile_inputs"),
    ("dup_columns_off", 'if col["name"] in seen:', "if False:", "hostile_inputs"),
    ("empty_rows_list_ok", "if type(rows) is not list or not rows:", "if type(rows) is not list:",
     "hostile_inputs"),
    ("nan_constant_off", "parse_constant=_no_constant, ", "", "hostile_inputs"),
    ("dup_json_key_off", "if k in out:", "if False:", "hostile_inputs"),
    ("empty_rows_file_ok", "if type(text) is not str or not text.strip():", "if type(text) is not str:",
     "hostile_inputs"),
    ("nonfinite_float_ok", "(type(v) is float and math.isfinite(v))", "(type(v) is float)",
     "hostile_inputs"),
    ("int_bound_check_off", 'if typ == "int" and type(v) is not int:', "if False:", "hostile_inputs"),
    ("key_required_off", 'if col["key"] and (not col["required"] or typ not in ("int", "string", "date")):',
     "if False:", "hostile_inputs"),
    ("now_not_parsed", "ref = parse_date(now)", "ref = 0", "hostile_inputs"),
]

# 7. date parsing
MUTANTS += [
    ("date_anchor_allows_newline", 'Z)?\\Z")', 'Z)?$")', "boundary"),
    ("date_accepts_unicode_digits", 'DATE_RE = re.compile(r"^([0-9]{4})', 'DATE_RE = re.compile(r"^(\\d{4})',
     "boundary"),
    ("date_day_up_to_31", "1 <= d <= calendar.monthrange(y, mo)[1]", "1 <= d <= 31", "boundary"),
    ("date_hour_24", "hh < 24", "hh < 25", "boundary"),
    ("date_minute_60", "mi < 60", "mi < 61", "boundary"),
    ("date_second_60", "ss < 60", "ss < 61", "boundary"),
]

# 8. diff rules
MUTANTS += [
    ("rename_off", 'if a["name"] not in renames.values() and _attrs(r) == _attrs(a):', "if False:",
     "diff_fixtures"),
    ("key_diff_off", "if old_keys != set(key_columns(new)):", "if False:", "diff_fixtures"),
    ("key_rename_map_off", "renames.get(k, k)", "k", "boundary"),
    ("enum_removed_ignores_closed", "for v in ea:", 'for v in [x for x in ea if x != "closed"]:',
     "diff_fixtures"),
    ("enum_added_ignores_returned", "for v in eb:", 'for v in [x for x in eb if x != "returned"]:',
     "diff_fixtures"),
    ("widening_off", 'WIDENING = (("int", "float"),)', "WIDENING = ()", "diff_fixtures"),
    ("widening_float_to_int", 'WIDENING = (("int", "float"),)',
     'WIDENING = (("int", "float"), ("float", "int"))', "diff_fixtures"),
    ("added_required_ignored", 'if col["required"]:\n            out.append(Change("required_column_added"',
     'if False:\n            out.append(Change("required_column_added"', "diff_fixtures"),
    ("optional_to_required_off", 'if not a["required"] and b["required"]:', "if False:", "diff_fixtures"),
]

# 9. found by the adversarial QA pass (qa_ names) or added with the fixes after it. The tests in
# tests/test_qa_survivors.py kill them, and two are killed by the command line check.
# Not a mutant: replacing `y >= 1` with `y >= 0` in parse_date. Year 0 still raises ValueError
# inside calendar.timegm, so the behaviour is the same and no check can tell the copies apart.
MUTANTS += [
    ("qa_min_eq_max_rejected", 'col["min"] > col["max"]', 'col["min"] >= col["max"]', "test_run"),
    ("qa_name_re_dollar", ']*\\Z")', ']*$")', "test_run"),
    ("qa_name_may_start_digit", 'NAME_RE = re.compile(r"^[A-Za-z_]', 'NAME_RE = re.compile(r"^[A-Za-z0-9_]',
     "test_run"),
    ("qa_staleness_zero_rejected", "type(v) is not int or v < 0:", "type(v) is not int or v <= 0:",
     "test_run"),
    ("qa_key_detail_wrong_row", '"same key as row %d" % seen[vals]', '"same key as row %d" % 1', "test_run"),
    ("qa_attrs_drop_key", 'col.get("key", False), col.get("max_staleness_seconds"))',
     'False, col.get("max_staleness_seconds"))', "test_run"),
    ("qa_attrs_drop_staleness", 'col.get("key", False), col.get("max_staleness_seconds"))',
     'col.get("key", False), None)', "test_run"),
    ("qa_attrs_drop_min", 'col.get("min"), col.get("max"), col.get("key", False)',
     'None, col.get("max"), col.get("key", False)', "test_run"),
    ("qa_attrs_drop_enum", 'frozenset(col["enum"]) if "enum" in col else None', "None", "test_run"),
    ("qa_rename_not_exclusive", 'a["name"] not in renames.values() and ', "", "test_run"),
    ("qa_key_dedupe_no_type_gate",
     "all(row.get(k) is not None and _type_error(types[k], row.get(k)) is None for k in keys)",
     "all(row.get(k) is not None for k in keys)", "test_run"),
    ("qa_label_swapped", '"BREAKING" if SEVERITY[ch.cls] else "compatible"',
     '"compatible" if SEVERITY[ch.cls] else "BREAKING"', "test_run"),
    ("qa_summary_counts_swapped", '"%d breaking, %d compatible" % (\n                bad, len(changes) - bad)',
     '"%d breaking, %d compatible" % (\n                len(changes) - bad, bad)', "test_run"),
    ("qa_extra_contract_key_allowed", 'sorted(c) != ["columns", "name"]',
     '"columns" not in c or "name" not in c', "test_run"),
    ("qa_bool_col_accepts_int", "ok = type(v) is bool", "ok = type(v) in (bool, int)", "test_run"),
    ("qa_float_col_accepts_str", "ok = _is_num(v)", "ok = _is_num(v) or type(v) is str", "test_run"),
    ("qa_stale_detail_wrong", '"%d seconds old, limit %d" % (\n                        age, col["max_staleness_seconds"])',
     '"%d seconds old, limit %d" % (\n                        age, age)', "test_run"),
    ("limit_overflow_ok", "return _is_num(v) and math.isfinite(float(v))", "return _is_num(v)", "test_run"),
    ("nonfinite_text_generic", 'if typ == "float" and type(v) is float:', "if False:", "test_run"),
    ("qa_diff_exit_on_any_change", "return 1 if bad else 0", "return 1 if changes else 0", "cli"),
    ("qa_diff_argc_loose", 'len(argv) == 3 and argv[0] == "diff"', 'len(argv) >= 3 and argv[0] == "diff"',
     "cli"),
]

MutantResult = namedtuple("MutantResult", "name killed failing expected")
Report = namedtuple("Report", "control_ok control_failing mutants")


def apply_edit(src, old, new):
    """Replace exactly one occurrence; refuse a no-op or ambiguous edit."""
    if src.count(old) != 1:
        raise ValueError("edit target found %d times: %r" % (src.count(old), old))
    out = src.replace(old, new)
    if out == src:
        raise ValueError("edit does not change the source: %r" % old)
    return out


def _failing(path, expected=None):
    """Names of the checks that fail for the engine copy at path, from every check verify runs.
    The slow checks (cli, test run, fixture files) are skipped only when the named check has
    already failed, so a mutant is reported as surviving only after all of them have run."""
    try:
        failing = checks.failing_names(checks.load_engine(path))
    except Exception as exc:  # a copy that does not even load fails every check
        return list(checks.CHECK_NAMES + checks.SLOW_NAMES) + ["error:%s" % type(exc).__name__]
    if expected is None or expected not in failing:
        failing += [r.name for r in checks.run_slow(path) if not r.ok]
    return failing


def _write(directory, src):
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "dcg.py")
    with open(path, "w") as f:
        f.write(src)
    return path


def run(tmpdir, src_path):
    with open(src_path) as f:
        src = f.read()
    control_failing = _failing(_write(os.path.join(tmpdir, "control"), src))  # runs every check
    results = []
    for name, old, new, expected in MUTANTS:
        try:
            path = _write(os.path.join(tmpdir, name), apply_edit(src, old, new))
        except ValueError:
            results.append(MutantResult(name, False, [], expected))
            continue
        failing = _failing(path, expected)
        results.append(MutantResult(name, expected in failing, failing, expected))
    return Report(not control_failing, control_failing, results)


def report_lines(report):
    lines = ["control: %s" % ("clean copy passes every check" if report.control_ok
                              else "clean copy fails " + ",".join(report.control_failing))]
    for m in report.mutants:
        lines.append("%s %s: caught by %s" % ("killed  " if m.killed else "SURVIVED", m.name, m.expected))
    killed = sum(1 for m in report.mutants if m.killed)
    lines.append("mutants killed %d/%d" % (killed, len(report.mutants)))
    return lines


def all_killed(report):
    return report.control_ok and bool(report.mutants) and all(m.killed for m in report.mutants)


USAGE = "usage: mutants.py (takes no arguments; set DCG_ENGINE to mutate another engine file)"


def main(argv):
    if argv:
        print(USAGE)
        return 2
    path = os.environ.get("DCG_ENGINE") or os.path.join(HERE, "dcg.py")
    report = run(os.path.join(HERE, ".tmp", "mutants"), path)
    for line in report_lines(report):
        print(line)
    return 0 if all_killed(report) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
