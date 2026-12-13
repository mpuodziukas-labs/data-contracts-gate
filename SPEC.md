# SPEC: data contract gate

Problem: show, with seeded synthetic fixtures and a mutation check, that a contract check blocks breaking changes to a dataset before they ship.

Audience: reviewers who want a runnable check of the idea, not a data platform.

## Fixed parameters

- Contract: JSON object with exactly `name` and `columns`. Column types are string, int, float, bool, date.
- Reference time for the data check is an argument. Fixture reference time is the same fixed value in every case.
- Fixture seed is fixed inside make_fixtures.py.
- `min` equal to `max` is a valid contract. A `min` or `max` that is non-finite, or too large to convert to a float, is rejected for int and float columns alike.
- A name (contract or column) matches letter or underscore first, then letters, digits and underscores only, with no trailing newline.
- `max_staleness_seconds` of 0 is valid. A value dated at or after the reference time passes and a value one second older fails.
- A float column given NaN or infinity reports `expected a finite float, got nan` (or inf), not a type name twice.

## Requirements (each is pass or fail)

- R1 Diff: every pair in fixtures/diff_cases.tsv gives exactly the listed changes and the listed verdict, and the fifteen change classes (nine breaking, six compatible) each appear in at least one pair.
- R2 `dcg.py diff` prints one line per change, labelled `BREAKING` for the nine breaking classes and `compatible` for the other six, then one summary line (`diff: N breaking, M compatible`, or `diff: no changes`). It exits 1 when any change is breaking, 0 otherwise. Two columns are one rename only when type, required, enum, min, max, key flag and staleness are all equal, and one added column absorbs at most one removed column.
- R3 Data check: each good row set gives no violation and each bad row set gives exactly the planted violations for type, required, enum, min, max, key and stale. The reference time is an argument and the wall clock is never read.
- R4 Boundaries: a value equal to min or max passes and one step outside fails, for int and float; staleness exactly at the limit passes and one second over fails; the same holds for the diff of each limit in both directions, for each enum value, and for date field limits.
- R5 Hostile input: input that is not a list, null, the wrong shape, non-finite numbers, a bool where a number is expected, duplicate column names, duplicate JSON keys and an empty file each raise ValueError or are reported as a failure, never a pass and never a raw traceback. Any unknown command line argument prints usage and exits 2 for every script.
- R6 `/usr/bin/python3 -I verify.py` is the one command. It exits 0 and its last line is `VERIFY 8/8`; it exits 1 when any check or mutant misses. Its test run covers every `tests/test_*.py` except `test_spec.py` (which runs verify itself). A test file that executes zero tests fails the run. CI runs every test file by discovery and then verify.
- R7 Mutation check: the unmodified copy passes every check (the four engine checks, the command line check, the test run and the fixture file check); each mutant fails the check named for it, and a mutant counts as surviving only after all of those checks ran. Mutants cover each breaking class treated as compatible, each data rule off, each diff limit and each data limit compared with the wrong operator in both directions, one enum value dropped from the check per value, and the weaknesses an adversarial pass found: contract validation, rename identity, key detail, printed label and summary counts, row types for bool and float, exit code and argument count. Each edit must change the source exactly once. The year-zero edit (`y >= 1` to `y >= 0` in parse_date) is not a mutant: year 0 still raises ValueError inside calendar.timegm, so the copy behaves the same.
- R8 Fixture files on disk equal the output of the seeded generator and the generator is deterministic.
- R9 README line 1 is `# data-contracts-gate`, line 2 is blank, line 3 starts with `Proves: `. Its Results block equals the output of `verify.py`. It says once that the data is synthetic, says it is not an implementation of the Open Data Contract Standard, and lists what is not checked. Every figure in its prose appears in the verify output, except the version in "Python X.Y or newer", which must equal the oldest version in the CI matrix.
- R10 Every file is ASCII only. Python files import the standard library only, with no network module. No file names an internal tool, path or person.

## Commands

| Check | Command |
|---|---|
| All requirements | `make verify` |
| Test files | `make test` |
| Mutation check | `make mutants` |

## Out of scope

Real datasets, a registry, notification routing, semantic checks, patterns, nested data, other time zones, any claim of conformance to a published standard.

## Threats to the claim

- A mutant list is finite. A weakening that is not in the list is not shown to be caught.
- Fixtures are small. A passing check says nothing about large or messy real data.
- The gate treats a column rename as breaking only when the old and new column match exactly apart from the name.
- A model of change classes written by the author can miss a class that a real consumer cares about.
