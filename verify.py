"""One command: run every check and the mutation self-check.

Run: /usr/bin/python3 -I verify.py
Set DCG_ENGINE to a file path to verify a different engine copy.
Last line is VERIFY N/N and the exit code is 0 only when all pass.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import checks  # noqa: E402
import mutants  # noqa: E402


def main(argv):
    if argv:
        print("usage: verify.py (takes no arguments; set DCG_ENGINE to test another engine file)")
        return 2
    engine_path = os.environ.get("DCG_ENGINE") or os.path.join(HERE, "dcg.py")
    results = []
    try:
        engine = checks.load_engine(engine_path)
        results += checks.run_all(engine)
    except Exception as exc:
        print("FAIL engine: could not run the checks (%s)" % type(exc).__name__)
        print("VERIFY 0/8")
        return 1
    results += checks.run_slow(engine_path)
    for r in results:
        print(checks.format_line(r))
    report = mutants.run(os.path.join(HERE, ".tmp", "mutants"), engine_path)
    for line in mutants.report_lines(report):
        print(line)
    results.append(checks.Result("mutation", mutants.all_killed(report), "", ""))
    passed = sum(1 for r in results if r.ok)
    print("VERIFY %d/%d" % (passed, len(results)))
    return 0 if passed == len(results) == 8 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
