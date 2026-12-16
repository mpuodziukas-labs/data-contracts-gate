# data-contracts-gate

Shows: a contract check blocks breaking changes to a dataset before they ship. It diffs two contract versions class by class and validates rows against a contract. A mutation check shows that each change class, data rule and numeric boundary matters.

<!-- if-then:begin sha=1f754347 -->
Blocks a breaking change between two versions of a dataset contract.

| if | then | expect |
|---|---|---|
| you want to see the bundled planted contract column_removed fail the diff | run `python3 -I dcg.py diff fixtures/contracts/base.json fixtures/contracts/column_removed.json` | exit 1, last lines below |

```text
BREAKING column_removed note: column no longer present
diff: 1 breaking, 0 compatible
```

| caught | limit |
|---|---|
| 1 breaking change: column_removed (column no longer present); 0 compatible | The contract format is a small custom one, not the Open Data Contract Standard, and the gate reads whole files into memory. |

Exit 1 here is the gate holding this repo's own planted cases. It does not grade any other result.
<!-- if-then:end -->

A small data contract gate in standard-library Python. A contract is a JSON file that lists columns. The gate does two things. It compares an old contract to a new one and exits 1 on any breaking change. It checks JSONL rows against one contract.

This is not an implementation of the Open Data Contract Standard. The format is a small one of my own. I chose it so a test can reach every rule at its exact limit.

## Honesty Statement

The fixtures are synthetic: they are generated from a fixed seed inside this repository and nothing is taken from a real dataset. A pass shows the gate behaves as specified on these contracts and rows, not that it suits any particular pipeline.

## Quickstart

```
python3 -I verify.py
python3 -m unittest discover -s tests -p "test_*.py"
python3 -I dcg.py diff fixtures/contracts/base.json fixtures/contracts/column_removed.json
python3 -I dcg.py check fixtures/contracts/base.json fixtures/rows/bad_enum.jsonl --now 2026-06-01T12:00:00Z
```

`verify.py` runs the fixture tables, the hostile-input check, the boundary check, the command line check, the test run and the fixture file check. It then runs the mutation check. It prints one line per item, ends with `VERIFY N/N` and exits 1 on any miss. The test run covers every test file except `tests/test_spec.py`, which runs `verify.py` itself, and a test file that executes zero tests fails. The mutation check scores each weakened copy against all of those checks. A copy that only the command line check or the test run catches counts as killed. It needs Python 3.10 or newer and no network. The check writes mutant copies of the engine to `.tmp/` (gitignored). Every script prints usage and exits 2 on an unknown argument.

The selftest is `make selftest`, which runs `mutants.py`, the planted-breakage run.

`make_fixtures.py --write` rewrites every fixture from the seed. A check compares the files on disk to that output.

## Contract format

```
{
  "name": "orders",
  "columns": [
    {"name": "order_id", "type": "int", "required": true, "key": true, "min": 1, "max": 1000000},
    {"name": "status", "type": "string", "required": true, "enum": ["new", "active", "closed"]},
    {"name": "updated_at", "type": "date", "required": true, "max_staleness_seconds": 3600}
  ]
}
```

- Types are string, int, float, bool and date. A date is `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`, read as UTC.
- `required` is mandatory on every column. The contract allows `enum` on string and int columns, `min` and `max` on int and float columns, and `max_staleness_seconds` on date columns.
- A key column must be required and be an int, string or date. Several key columns form one composite key.
- The gate rejects unknown keys at the top level or in a column. It rejects duplicate column names, bool bounds, non-finite or oversized limits and `min` above `max`. `min` equal to `max` is valid.
- A column or contract name starts with a letter or underscore, uses only letters, digits and underscores, and may not end in a newline.
- `max_staleness_seconds` of zero is valid: a value at or after the reference time passes and a value one second older fails.

## Check A: schema diff

`dcg.py diff V1 V2` prints one line per change and exits 1 if any change is breaking.

| Class | Verdict | Meaning |
|---|---|---|
| column_removed | breaking | a column is gone |
| column_renamed | breaking | a removed column and an added column match in everything but the name |
| type_narrowed | breaking | any type change except int to float |
| optional_to_required | breaking | an existing optional column became required |
| required_column_added | breaking | a new column that is required |
| enum_value_removed | breaking | an allowed value is gone |
| enum_introduced | breaking | a column with no value list now has one |
| range_tightened | breaking | a higher min, a lower max or a lower staleness limit, or a limit added |
| key_changed | breaking | the key columns differ, after following renames |
| optional_column_added | compatible | a new column that is optional |
| type_widened | compatible | int to float |
| required_relaxed | compatible | required became optional |
| enum_value_added | compatible | an allowed value was added |
| enum_dropped | compatible | the value list was removed |
| range_loosened | compatible | the opposite of a tightening |

## Check B: rows against a contract

`dcg.py check CONTRACT ROWS --now TIMESTAMP` prints one line per violation and exits 1 if there is any. The reference time is an argument. The gate never reads the wall clock.

| Rule | A row fails when |
|---|---|
| required | a required column is missing or null |
| type | the value is not the column type (a bool is not a number, a float is not an int, NaN and infinity are rejected) |
| enum | the value is not in the list |
| min, max | the value is below min or above max (equal to the limit passes) |
| key | the key values repeat an earlier row |
| stale | the date is older than the limit at the reference time (exactly at the limit passes) |

## Fixtures

`fixtures/diff_cases.tsv` holds one contract pair per change class with the expected verdict and the expected changes. `fixtures/data_cases.tsv` holds a good row set and a bad row set per data rule with the exact expected violations.

## Results

```
PASS diff_fixtures: expected every table row matches and all 15 change classes appear; actual 22/22 cases match, 15 classes covered
PASS data_fixtures: expected every row set gives exactly the planted violations; all 7 rules planted; actual 10/10 row sets match, 7 rules planted, 2 clean sets
PASS hostile_inputs: expected 85 hostile inputs each raise ValueError or are reported; actual 85/85 hold
PASS boundary: expected every exact-limit case holds; actual 51/51 pass
PASS cli: expected exit codes 0, 1 and 2 as specified, no traceback, one line per change; actual 17/17 cases hold
PASS test_run: expected every test file exits 0 and runs more than 0 tests; actual 77 tests run in 2 files
PASS fixture_files: expected files on disk equal the seeded generator output; actual 36/36 files match, 0 extra
control: clean copy passes every check
killed   severity_column_removed: caught by diff_fixtures
killed   severity_column_renamed: caught by diff_fixtures
killed   severity_type_narrowed: caught by diff_fixtures
killed   severity_optional_to_required: caught by diff_fixtures
killed   severity_required_column_added: caught by diff_fixtures
killed   severity_enum_value_removed: caught by diff_fixtures
killed   severity_enum_introduced: caught by diff_fixtures
killed   severity_range_tightened: caught by diff_fixtures
killed   severity_key_changed: caught by diff_fixtures
killed   diff_min_tighter_exclusive: caught by boundary
killed   diff_min_tighter_one_step: caught by boundary
killed   diff_min_looser_exclusive: caught by boundary
killed   diff_min_looser_one_step: caught by boundary
killed   diff_max_tighter_exclusive: caught by boundary
killed   diff_max_tighter_one_step: caught by boundary
killed   diff_max_looser_exclusive: caught by boundary
killed   diff_max_looser_one_step: caught by boundary
killed   diff_stale_tighter_exclusive: caught by boundary
killed   diff_stale_tighter_one_step: caught by boundary
killed   diff_stale_looser_exclusive: caught by boundary
killed   diff_stale_looser_one_step: caught by boundary
killed   rule_off_required: caught by data_fixtures
killed   rule_off_type: caught by data_fixtures
killed   rule_off_enum: caught by data_fixtures
killed   rule_off_min: caught by data_fixtures
killed   rule_off_max: caught by data_fixtures
killed   rule_off_key: caught by data_fixtures
killed   rule_off_stale: caught by data_fixtures
killed   data_min_exclusive: caught by boundary
killed   data_min_one_step_loose: caught by boundary
killed   data_max_exclusive: caught by boundary
killed   data_max_one_step_loose: caught by boundary
killed   data_stale_exclusive: caught by boundary
killed   data_stale_one_step_loose: caught by boundary
killed   data_enum_drops_new: caught by data_fixtures
killed   data_enum_drops_active: caught by data_fixtures
killed   data_enum_drops_closed: caught by data_fixtures
killed   bool_counts_as_int: caught by hostile_inputs
killed   dup_columns_off: caught by hostile_inputs
killed   empty_rows_list_ok: caught by hostile_inputs
killed   nan_constant_off: caught by hostile_inputs
killed   dup_json_key_off: caught by hostile_inputs
killed   empty_rows_file_ok: caught by hostile_inputs
killed   nonfinite_float_ok: caught by hostile_inputs
killed   int_bound_check_off: caught by hostile_inputs
killed   key_required_off: caught by hostile_inputs
killed   now_not_parsed: caught by hostile_inputs
killed   date_anchor_allows_newline: caught by boundary
killed   date_accepts_unicode_digits: caught by boundary
killed   date_day_up_to_31: caught by boundary
killed   date_hour_24: caught by boundary
killed   date_minute_60: caught by boundary
killed   date_second_60: caught by boundary
killed   rename_off: caught by diff_fixtures
killed   key_diff_off: caught by diff_fixtures
killed   key_rename_map_off: caught by boundary
killed   enum_removed_ignores_closed: caught by diff_fixtures
killed   enum_added_ignores_returned: caught by diff_fixtures
killed   widening_off: caught by diff_fixtures
killed   widening_float_to_int: caught by diff_fixtures
killed   added_required_ignored: caught by diff_fixtures
killed   optional_to_required_off: caught by diff_fixtures
killed   qa_min_eq_max_rejected: caught by test_run
killed   qa_name_re_dollar: caught by test_run
killed   qa_name_may_start_digit: caught by test_run
killed   qa_staleness_zero_rejected: caught by test_run
killed   qa_key_detail_wrong_row: caught by test_run
killed   qa_attrs_drop_key: caught by test_run
killed   qa_attrs_drop_staleness: caught by test_run
killed   qa_attrs_drop_min: caught by test_run
killed   qa_attrs_drop_enum: caught by test_run
killed   qa_rename_not_exclusive: caught by test_run
killed   qa_key_dedupe_no_type_gate: caught by test_run
killed   qa_label_swapped: caught by test_run
killed   qa_summary_counts_swapped: caught by test_run
killed   qa_extra_contract_key_allowed: caught by test_run
killed   qa_bool_col_accepts_int: caught by test_run
killed   qa_float_col_accepts_str: caught by test_run
killed   qa_stale_detail_wrong: caught by test_run
killed   limit_overflow_ok: caught by test_run
killed   nonfinite_text_generic: caught by test_run
killed   qa_diff_exit_on_any_change: caught by cli
killed   qa_diff_argc_loose: caught by cli
mutants killed 83/83
VERIFY 8/8
```

## What is not checked

- This is not an implementation of the Open Data Contract Standard, and a file written for that standard will not load here.
- Semantic meaning of a column. The gate flags a rename that keeps the meaning as breaking. It does not see a change that keeps the type but changes the meaning.
- The gate detects a rename only when the old and new column are identical apart from the name. A rename combined with another change shows as a removal plus an addition.
- Two unrelated columns with the same attributes read as a rename. The gate cannot tell a removal plus an addition from a rename when the definitions match.
- Column order and the order of composite key columns are not compared. A change of either reports no change.
- A date key written once as a plain date and once as a full timestamp for the same day is read as two different keys. It is not a duplicate.
- The gate rejects as bad input a rows file with a trailing blank line, or with a byte order mark at the start.
- Patterns, string length, nested or array values, null handling beyond required, foreign keys and cross-column rules.
- Future timestamps. The gate flags only age beyond the limit.
- Time zones other than UTC, and leap seconds.
- Data volume, distribution drift and row counts.
- The gate ignores extra columns in a row that the contract does not name.
- Who is allowed to change a contract, and whether a consumer actually breaks.

## Limitations

The mutation check shows the checks catch the listed weakened copies, not every possible weakening. The fixtures are small by design. The gate reads whole files into memory.
