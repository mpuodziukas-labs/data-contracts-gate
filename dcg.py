"""Data contract gate: compare two contract versions, check rows against one contract.

Standard library only, no network, no wall clock (the reference time is an argument).

Run: /usr/bin/python3 -I dcg.py diff V1.json V2.json
     /usr/bin/python3 -I dcg.py check CONTRACT.json ROWS.jsonl --now 2026-06-01T12:00:00Z
Exit 0 clean, 1 breaking change or violation or bad input, 2 usage.
"""
import calendar
import json
import math
import re
import sys
from collections import namedtuple

TYPES = ("string", "int", "float", "bool", "date")
COLUMN_KEYS = ("name", "type", "required", "enum", "min", "max", "key", "max_staleness_seconds")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")
DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2}):([0-9]{2})Z)?\Z")
WIDENING = (("int", "float"),)

Change = namedtuple("Change", "cls column detail")
Violation = namedtuple("Violation", "row column rule detail")

# True = breaking change, False = compatible
SEVERITY = {
    "column_removed": True,
    "column_renamed": True,
    "type_narrowed": True,
    "optional_to_required": True,
    "required_column_added": True,
    "enum_value_removed": True,
    "enum_introduced": True,
    "range_tightened": True,
    "key_changed": True,
    "optional_column_added": False,
    "type_widened": False,
    "required_relaxed": False,
    "enum_value_added": False,
    "enum_dropped": False,
    "range_loosened": False,
}


# ---- strict input ----

def _no_constant(name):
    raise ValueError("non-finite number %s" % name)


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key %s" % ascii(k))
        out[k] = v
    return out


def loads(text):
    """Parse one JSON value; reject empty input, NaN, Infinity and duplicate object keys."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty input")
    try:
        return json.loads(text, parse_constant=_no_constant, object_pairs_hook=_no_duplicates)
    except RecursionError:
        raise ValueError("nesting too deep")


def load_rows(text):
    """Parse JSONL: one object per line, no blank lines, at least one line."""
    if type(text) is not str or not text.strip():
        raise ValueError("empty rows file")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    rows = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            raise ValueError("line %d is empty" % n)
        row = loads(line)
        if type(row) is not dict:
            raise ValueError("line %d is not an object" % n)
        rows.append(row)
    return rows


def _is_num(v):
    return type(v) is int or (type(v) is float and math.isfinite(v))


def _is_limit(v):
    """A contract limit: a number that is finite and small enough to convert to a float."""
    try:
        return _is_num(v) and math.isfinite(float(v))
    except OverflowError:
        return False


def parse_date(s):
    """YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ to epoch seconds (UTC). Anything else is a ValueError."""
    if type(s) is not str:
        raise ValueError("date must be a string")
    m = DATE_RE.match(s)
    if not m:
        raise ValueError("not a date: %s" % ascii(s))
    y, mo, d, hh, mi, ss = [int(g) if g is not None else 0 for g in m.groups()]
    if not (y >= 1 and 1 <= mo <= 12 and 1 <= d <= calendar.monthrange(y, mo)[1]
            and hh < 24 and mi < 60 and ss < 60):
        raise ValueError("not a date: %s" % ascii(s))
    return calendar.timegm((y, mo, d, hh, mi, ss))


# ---- contract ----

def _check_column(col):
    if type(col) is not dict:
        raise ValueError("column must be an object")
    for k in col:
        if k not in COLUMN_KEYS:
            raise ValueError("unknown column key %s" % ascii(k))
    for k in ("name", "type", "required"):
        if k not in col:
            raise ValueError("column is missing %s" % k)
    name, typ = col["name"], col["type"]
    if type(name) is not str or not NAME_RE.match(name):
        raise ValueError("bad column name %s" % ascii(name))
    if type(typ) is not str or typ not in TYPES:
        raise ValueError("bad type for %s" % name)
    if type(col["required"]) is not bool:
        raise ValueError("required must be true or false for %s" % name)
    if "enum" in col:
        enum = col["enum"]
        if typ not in ("string", "int"):
            raise ValueError("enum needs a string or int column: %s" % name)
        if type(enum) is not list or not enum:
            raise ValueError("enum must be a non-empty list: %s" % name)
        want = str if typ == "string" else int
        if any(type(v) is not want for v in enum):
            raise ValueError("enum value of the wrong type: %s" % name)
        if len(set(enum)) != len(enum):
            raise ValueError("duplicate enum value: %s" % name)
    for k in ("min", "max"):
        if k not in col:
            continue
        if typ not in ("int", "float"):
            raise ValueError("%s needs an int or float column: %s" % (k, name))
        v = col[k]
        if typ == "int" and type(v) is not int:
            raise ValueError("%s must be an int: %s" % (k, name))
        if not _is_limit(v):
            raise ValueError("%s must be a finite number: %s" % (k, name))
    if "min" in col and "max" in col and col["min"] > col["max"]:
        raise ValueError("min is above max: %s" % name)
    if "key" in col:
        if type(col["key"]) is not bool:
            raise ValueError("key must be true or false: %s" % name)
        if col["key"] and (not col["required"] or typ not in ("int", "string", "date")):
            raise ValueError("a key column must be required and int, string or date: %s" % name)
    if "max_staleness_seconds" in col:
        v = col["max_staleness_seconds"]
        if typ != "date":
            raise ValueError("max_staleness_seconds needs a date column: %s" % name)
        if type(v) is not int or v < 0:
            raise ValueError("max_staleness_seconds must be an int of 0 or more: %s" % name)


def validate_contract(c):
    """Return c if it is a well-formed contract, else raise ValueError."""
    if type(c) is not dict or sorted(c) != ["columns", "name"]:
        raise ValueError("a contract is an object with exactly name and columns")
    if type(c["name"]) is not str or not NAME_RE.match(c["name"]):
        raise ValueError("bad contract name")
    cols = c["columns"]
    if type(cols) is not list or not cols:
        raise ValueError("columns must be a non-empty list")
    seen = set()
    for col in cols:
        _check_column(col)
        if col["name"] in seen:
            raise ValueError("duplicate column name %s" % ascii(col["name"]))
        seen.add(col["name"])
    return c


def key_columns(c):
    return tuple(col["name"] for col in c["columns"] if col.get("key", False))


# ---- check A: schema diff ----

def _min_tighter(old, new):
    if new is None or old is None:
        return new is not None
    return new > old  # min_tighter


def _min_looser(old, new):
    if new is None or old is None:
        return old is not None
    return new < old  # min_looser


def _max_tighter(old, new):
    if new is None or old is None:
        return new is not None
    return new < old  # max_tighter


def _max_looser(old, new):
    if new is None or old is None:
        return old is not None
    return new > old  # max_looser


def _stale_tighter(old, new):
    if new is None or old is None:
        return new is not None
    return new < old  # stale_tighter


def _stale_looser(old, new):
    if new is None or old is None:
        return old is not None
    return new > old  # stale_looser


def _attrs(col):
    return (col["type"], col["required"], frozenset(col["enum"]) if "enum" in col else None,
            col.get("min"), col.get("max"), col.get("key", False), col.get("max_staleness_seconds"))


def _show(v):
    return "none" if v is None else str(v)


def _compare(a, b):
    name = a["name"]
    out = []
    if a["type"] != b["type"]:
        if (a["type"], b["type"]) in WIDENING:
            out.append(Change("type_widened", name, "%s -> %s" % (a["type"], b["type"])))
        else:
            out.append(Change("type_narrowed", name, "%s -> %s" % (a["type"], b["type"])))
    if not a["required"] and b["required"]:
        out.append(Change("optional_to_required", name, "optional -> required"))
    if a["required"] and not b["required"]:
        out.append(Change("required_relaxed", name, "required -> optional"))
    ea, eb = a.get("enum"), b.get("enum")
    if ea is None and eb is not None:
        out.append(Change("enum_introduced", name, "values limited to %s" % ",".join(map(str, eb))))
    elif ea is not None and eb is None:
        out.append(Change("enum_dropped", name, "values no longer limited"))
    elif ea is not None:
        for v in ea:
            if v not in eb:
                out.append(Change("enum_value_removed", name, "value %s" % v))
        for v in eb:
            if v not in ea:
                out.append(Change("enum_value_added", name, "value %s" % v))
    for key, tighter, looser in (("min", _min_tighter, _min_looser),
                                 ("max", _max_tighter, _max_looser),
                                 ("max_staleness_seconds", _stale_tighter, _stale_looser)):
        old, new = a.get(key), b.get(key)
        if tighter(old, new):
            out.append(Change("range_tightened", name, "%s %s -> %s" % (key, _show(old), _show(new))))
        elif looser(old, new):
            out.append(Change("range_loosened", name, "%s %s -> %s" % (key, _show(old), _show(new))))
    return out


def diff(old, new):
    """Every change from contract old to contract new, as Change tuples in a stable order."""
    validate_contract(old)
    validate_contract(new)
    old_by = {c["name"]: c for c in old["columns"]}
    new_by = {c["name"]: c for c in new["columns"]}
    removed = [c for c in old["columns"] if c["name"] not in new_by]
    added = [c for c in new["columns"] if c["name"] not in old_by]
    renames = {}
    for r in removed:
        for a in added:
            if a["name"] not in renames.values() and _attrs(r) == _attrs(a):
                renames[r["name"]] = a["name"]
                break
    out = []
    for col in old["columns"]:
        name = col["name"]
        if name in renames:
            out.append(Change("column_renamed", name, "-> %s" % renames[name]))
        elif name not in new_by:
            out.append(Change("column_removed", name, "column no longer present"))
        else:
            out.extend(_compare(col, new_by[name]))
    for col in added:
        if col["name"] in renames.values():
            continue
        if col["required"]:
            out.append(Change("required_column_added", col["name"], "new required column"))
        else:
            out.append(Change("optional_column_added", col["name"], "new optional column"))
    old_keys = set(renames.get(k, k) for k in key_columns(old))
    if old_keys != set(key_columns(new)):
        out.append(Change("key_changed", "*", "key (%s) -> (%s)" % (
            ",".join(key_columns(old)), ",".join(key_columns(new)))))
    return out


def format_change(ch):
    return "%s %s %s: %s" % ("BREAKING" if SEVERITY[ch.cls] else "compatible", ch.cls, ch.column, ch.detail)


# ---- check B: rows against a contract ----

def _type_error(typ, v):
    if typ == "string":
        ok = type(v) is str
    elif typ == "int":
        ok = type(v) is int
    elif typ == "float":
        ok = _is_num(v)
    elif typ == "bool":
        ok = type(v) is bool
    else:
        try:
            parse_date(v)
            ok = True
        except ValueError:
            ok = False
    if ok:
        return None
    if typ == "float" and type(v) is float:
        return "expected a finite float, got %s" % v
    return "expected %s, got %s" % (typ, type(v).__name__)


def check_rows(contract, rows, now):
    """Violations of the contract by the rows, at the fixed reference time `now`."""
    validate_contract(contract)
    if type(rows) is not list or not rows:
        raise ValueError("rows must be a non-empty list")
    ref = parse_date(now)
    keys = key_columns(contract)
    types = {c["name"]: c["type"] for c in contract["columns"]}
    out = []
    seen = {}
    for i, row in enumerate(rows, 1):
        if type(row) is not dict:
            raise ValueError("row %d is not an object" % i)
        for col in contract["columns"]:
            name = col["name"]
            v = row.get(name)
            if v is None:
                if col["required"]:
                    out.append(Violation(i, name, "required", "missing or null"))
                continue
            msg = _type_error(col["type"], v)
            if msg:
                out.append(Violation(i, name, "type", msg))
                continue
            if "enum" in col and v not in col["enum"]:
                out.append(Violation(i, name, "enum", "%s not in the allowed values" % ascii(v)))
            if "min" in col and v < col["min"]:
                out.append(Violation(i, name, "min", "%s below %s" % (v, col["min"])))
            if "max" in col and v > col["max"]:
                out.append(Violation(i, name, "max", "%s above %s" % (v, col["max"])))
            if "max_staleness_seconds" in col:
                age = ref - parse_date(v)
                if age > col["max_staleness_seconds"]:
                    out.append(Violation(i, name, "stale", "%d seconds old, limit %d" % (
                        age, col["max_staleness_seconds"])))
        if keys:
            vals = tuple(row.get(k) for k in keys)
            if all(row.get(k) is not None and _type_error(types[k], row.get(k)) is None for k in keys):
                if vals in seen:
                    out.append(Violation(i, "+".join(keys), "key", "same key as row %d" % seen[vals]))
                else:
                    seen[vals] = i
    return out


def format_violation(v):
    return "row %d %s %s: %s" % (v.row, v.column, v.rule, v.detail)


# ---- command line ----

USAGE = ("usage: dcg.py diff V1.json V2.json\n"
         "       dcg.py check CONTRACT.json ROWS.jsonl --now TIMESTAMP")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main(argv):
    if len(argv) == 3 and argv[0] == "diff":
        mode = "diff"
    elif len(argv) == 5 and argv[0] == "check" and argv[3] == "--now":
        mode = "check"
    else:
        print(USAGE)
        return 2
    try:
        if mode == "diff":
            changes = diff(loads(_read(argv[1])), loads(_read(argv[2])))
            for ch in changes:
                print(format_change(ch))
            bad = sum(1 for ch in changes if SEVERITY[ch.cls])
            print("diff: %s" % ("no changes" if not changes else "%d breaking, %d compatible" % (
                bad, len(changes) - bad)))
            return 1 if bad else 0
        rows = load_rows(_read(argv[2]))
        found = check_rows(loads(_read(argv[1])), rows, argv[4])
        for v in found:
            print(format_violation(v))
        print("check: %s" % ("ok, %d rows" % len(rows) if not found else "%d violations in %d rows" % (
            len(found), len(rows))))
        return 1 if found else 0
    except (ValueError, OSError) as exc:
        print("error: %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
