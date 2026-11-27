"""Builds every fixture file from a fixed seed. All data is synthetic.

Run: /usr/bin/python3 -I make_fixtures.py --write   (rewrites fixtures/)
The expected verdicts and violations are written by hand next to each planted change,
not computed by the checker.
"""
import copy
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

SEED = 20261126
NOW = "2026-06-01T12:00:00Z"
NOW_EPOCH = 1780315200  # 2026-06-01T12:00:00Z
STATUSES = ["new", "active", "closed"]

BASE = {
    "name": "orders",
    "columns": [
        {"name": "order_id", "type": "int", "required": True, "key": True, "min": 1, "max": 1000000},
        {"name": "status", "type": "string", "required": True, "enum": ["new", "active", "closed"]},
        {"name": "amount", "type": "float", "required": True, "min": 0.0, "max": 10000.0},
        {"name": "qty", "type": "int", "required": True, "min": 1, "max": 100},
        {"name": "note", "type": "string", "required": False},
        {"name": "shipped", "type": "bool", "required": False},
        {"name": "updated_at", "type": "date", "required": True, "max_staleness_seconds": 3600},
    ],
}


def _col(c, name):
    return [x for x in c["columns"] if x["name"] == name][0]


def _drop(c, name):
    c["columns"] = [x for x in c["columns"] if x["name"] != name]


def _rename(c):
    _col(c, "note")["name"] = "remark"


def _float_to_int(c):
    a = _col(c, "amount")
    a.update({"type": "int", "min": 0, "max": 10000})


def _set(name, **kw):
    def f(c):
        _col(c, name).update(kw)
    return f


def _add(**kw):
    def f(c):
        d = {"name": "region", "type": "string", "required": False}
        d.update(kw)
        c["columns"].append(d)
    return f


def _drop_enum(c):
    del _col(c, "status")["enum"]


def _mixed(c):
    _drop(c, "note")
    _add(type="int")(c)


# case name, edit, expected changes as class@column (hand written, in output order)
DIFF_CASES = [
    ("identical", lambda c: None, ""),
    ("column_removed", lambda c: _drop(c, "note"), "column_removed@note"),
    ("column_renamed", _rename, "column_renamed@note"),
    ("type_narrowed_float_to_int", _float_to_int, "type_narrowed@amount"),
    ("type_narrowed_string_to_int", _set("note", type="int"), "type_narrowed@note"),
    ("optional_to_required", _set("shipped", required=True), "optional_to_required@shipped"),
    ("required_column_added", _add(required=True), "required_column_added@region"),
    ("enum_value_removed", _set("status", enum=["new", "active"]), "enum_value_removed@status"),
    ("enum_introduced", _set("note", enum=["gift", "rush"]), "enum_introduced@note"),
    ("range_tightened_min", _set("qty", min=2), "range_tightened@qty"),
    ("range_tightened_max", _set("qty", max=99), "range_tightened@qty"),
    ("range_tightened_staleness", _set("updated_at", max_staleness_seconds=3599),
     "range_tightened@updated_at"),
    ("key_changed", _set("updated_at", key=True), "key_changed@*"),
    ("optional_column_added", _add(), "optional_column_added@region"),
    ("type_widened_int_to_float", _set("qty", type="float"), "type_widened@qty"),
    ("enum_value_added", _set("status", enum=["new", "active", "closed", "returned"]),
     "enum_value_added@status"),
    ("enum_dropped", _drop_enum, "enum_dropped@status"),
    ("range_loosened_min", _set("qty", min=0), "range_loosened@qty"),
    ("range_loosened_max", _set("qty", max=101), "range_loosened@qty"),
    ("range_loosened_staleness", _set("updated_at", max_staleness_seconds=7200),
     "range_loosened@updated_at"),
    ("required_relaxed", _set("status", required=False), "required_relaxed@status"),
    ("mixed_breaking_and_compatible", _mixed, "column_removed@note,optional_column_added@region"),
]

BREAKING = {"column_removed", "column_renamed", "type_narrowed", "optional_to_required",
            "required_column_added", "enum_value_removed", "enum_introduced", "range_tightened",
            "key_changed"}


def _stamp(seconds_ago):
    t = NOW_EPOCH - seconds_ago
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def good_rows(n=40):
    rng = random.Random(SEED)
    rows = []
    for i in range(1, n + 1):
        row = {"order_id": i,
               "status": STATUSES[i - 1] if i <= 3 else rng.choice(STATUSES),
               "amount": round(rng.uniform(1, 5000), 2),
               "qty": rng.randint(1, 100),
               "updated_at": _stamp(rng.randint(0, 3600))}
        pick = rng.randint(0, 2)
        if pick == 0:
            row["note"] = rng.choice(["gift", "rush", "fragile"])
        elif pick == 1:
            row["note"] = None
        if rng.randint(0, 1):
            row["shipped"] = bool(rng.randint(0, 1))
        rows.append(row)
    return rows


def _plant(plants):
    """plants: list of (row number, column, value or DELETE, expected rule)."""
    rows = copy.deepcopy(good_rows()[:6])
    expected = []
    for n, column, value, rule in plants:
        if value is DELETE:
            rows[n - 1].pop(column, None)
        else:
            rows[n - 1][column] = value
        expected.append("%d:%s:%s" % (n, column, rule))
    return rows, expected


DELETE = object()

# name, plants; the expected list is written next to each plant
BAD_SETS = [
    ("bad_type", [(2, "qty", "7", "type"), (3, "amount", True, "type"),
                  (4, "order_id", 4.5, "type"), (5, "updated_at", "2026-13-45", "type")]),
    ("bad_required", [(2, "status", DELETE, "required"), (3, "amount", None, "required"),
                      (4, "updated_at", DELETE, "required")]),
    ("bad_enum", [(2, "status", "archived", "enum"), (3, "status", "NEW", "enum")]),
    ("bad_min", [(2, "qty", 0, "min"), (3, "amount", -0.01, "min"), (4, "order_id", 0, "min")]),
    ("bad_max", [(2, "qty", 101, "max"), (3, "amount", 10000.01, "max"),
                 (4, "order_id", 1000001, "max")]),
    ("bad_key", [(4, "order_id", 2, "key")]),
    ("bad_stale", [(2, "updated_at", _stamp(3601), "stale"),
                   (3, "updated_at", _stamp(86400), "stale")]),
]

GOOD_BOUNDARY = [
    {"order_id": 1, "status": "new", "amount": 0, "qty": 1, "updated_at": _stamp(3600)},
    {"order_id": 1000000, "status": "active", "amount": 10000.0, "qty": 100, "updated_at": _stamp(3600)},
    {"order_id": 2, "status": "closed", "amount": 0.0, "qty": 100, "updated_at": _stamp(3599)},
    {"order_id": 3, "status": "new", "amount": 0.01, "qty": 99, "updated_at": _stamp(1)},
    {"order_id": 4, "status": "new", "amount": 9999.99, "qty": 2, "updated_at": _stamp(0)},
]
# one step outside every limit; each row has exactly one defect
BAD_BOUNDARY = [
    {"order_id": 5, "status": "new", "amount": 1.0, "qty": 0, "updated_at": _stamp(10)},
    {"order_id": 6, "status": "new", "amount": 1.0, "qty": 101, "updated_at": _stamp(10)},
    {"order_id": 7, "status": "new", "amount": -0.01, "qty": 5, "updated_at": _stamp(10)},
    {"order_id": 8, "status": "new", "amount": 10000.01, "qty": 5, "updated_at": _stamp(10)},
    {"order_id": 0, "status": "new", "amount": 1.0, "qty": 5, "updated_at": _stamp(10)},
    {"order_id": 1000001, "status": "new", "amount": 1.0, "qty": 5, "updated_at": _stamp(10)},
    {"order_id": 9, "status": "new", "amount": 1.0, "qty": 5, "updated_at": _stamp(3601)},
]
BAD_BOUNDARY_EXPECTED = ["1:qty:min", "2:qty:max", "3:amount:min", "4:amount:max",
                         "5:order_id:min", "6:order_id:max", "7:updated_at:stale"]


def _jsonl(rows):
    return "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)


def _json(obj):
    return json.dumps(obj, indent=2, sort_keys=False) + "\n"


def build():
    """Return {relative path: text} for every fixture file."""
    files = {"fixtures/contracts/base.json": _json(BASE)}
    diff_lines = []
    for name, edit, expected in DIFF_CASES:
        c = copy.deepcopy(BASE)
        edit(c)
        files["fixtures/contracts/%s.json" % name] = _json(c)
        classes = [e.split("@")[0] for e in expected.split(",")] if expected else []
        if not classes:
            verdict = "none"
        elif any(k in BREAKING for k in classes):
            verdict = "breaking"
        else:
            verdict = "compatible"
        diff_lines.append("\t".join([name, "contracts/base.json", "contracts/%s.json" % name,
                                     verdict, expected or "-"]))
    files["fixtures/diff_cases.tsv"] = "\n".join(diff_lines) + "\n"

    data_lines = []
    files["fixtures/rows/good.jsonl"] = _jsonl(good_rows())
    data_lines.append("\t".join(["good", "contracts/base.json", "rows/good.jsonl", NOW, "-"]))
    files["fixtures/rows/good_boundary.jsonl"] = _jsonl(GOOD_BOUNDARY)
    data_lines.append("\t".join(["good_boundary", "contracts/base.json",
                                 "rows/good_boundary.jsonl", NOW, "-"]))
    for name, plants in BAD_SETS:
        rows, expected = _plant(plants)
        files["fixtures/rows/%s.jsonl" % name] = _jsonl(rows)
        data_lines.append("\t".join([name, "contracts/base.json", "rows/%s.jsonl" % name, NOW,
                                     ",".join(expected)]))
    files["fixtures/rows/bad_boundary.jsonl"] = _jsonl(BAD_BOUNDARY)
    data_lines.append("\t".join(["bad_boundary", "contracts/base.json",
                                 "rows/bad_boundary.jsonl", NOW, ",".join(BAD_BOUNDARY_EXPECTED)]))
    files["fixtures/data_cases.tsv"] = "\n".join(data_lines) + "\n"
    files["fixtures/rows/empty.jsonl"] = ""
    return files


def main(argv):
    if argv != ["--write"] and argv != []:
        print("usage: make_fixtures.py [--write]")
        return 2
    files = build()
    if argv:
        for rel, text in files.items():
            path = os.path.join(HERE, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
    print("fixture files %d" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
