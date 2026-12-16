"""Requirement tests (R1 to R10 in SPEC.md). Run: /usr/bin/python3 -I tests/test_spec.py"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import checks  # noqa: E402
import make_fixtures  # noqa: E402
import mutants  # noqa: E402

E = checks.load_engine(os.path.join(ROOT, "dcg.py"))
PY = [sys.executable, "-I"]


def run(args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run(PY + args, capture_output=True, text=True, timeout=600, cwd=ROOT, env=e)
    return p.returncode, p.stdout + p.stderr


_VERIFY = []


def verify_once():
    if not _VERIFY:
        _VERIFY.append(run([os.path.join(ROOT, "verify.py")]))
    return _VERIFY[0]


class TestDiff(unittest.TestCase):
    def test_R1_fixture_table_matches(self):
        r = checks.diff_fixtures(E)
        self.assertTrue(r.ok, r.actual)

    def test_R1_every_class_has_a_severity(self):
        self.assertEqual(sorted(E.SEVERITY), sorted(checks.ALL_CLASSES))

    def test_R1_breaking_set_is_exactly_the_stated_one(self):
        self.assertEqual(sorted(k for k, v in E.SEVERITY.items() if v), sorted(make_fixtures.BREAKING))

    def test_R2_exit_1_on_breaking_and_one_line_per_change(self):
        base = os.path.join(ROOT, "fixtures", "contracts", "base.json")
        other = os.path.join(ROOT, "fixtures", "contracts", "mixed_breaking_and_compatible.json")
        rc, out = run([os.path.join(ROOT, "dcg.py"), "diff", base, other])
        self.assertEqual(rc, 1, out)
        self.assertEqual(len([x for x in out.splitlines() if x.startswith(("BREAKING", "compatible"))]), 2)

    def test_R2_exit_0_when_compatible(self):
        base = os.path.join(ROOT, "fixtures", "contracts", "base.json")
        other = os.path.join(ROOT, "fixtures", "contracts", "enum_value_added.json")
        rc, out = run([os.path.join(ROOT, "dcg.py"), "diff", base, other])
        self.assertEqual(rc, 0, out)


class TestData(unittest.TestCase):
    def test_R3_row_sets_match_planted_violations(self):
        r = checks.data_fixtures(E)
        self.assertTrue(r.ok, r.actual)

    def test_R3_now_is_an_argument_not_the_clock(self):
        rows = [checks.good_row(ts="2026-06-01T11:00:00Z")]
        self.assertEqual(checks.run_rows(E, checks.data_contract(), rows, "2026-06-01T12:00:00Z"), [])
        self.assertEqual(checks.run_rows(E, checks.data_contract(), rows, "2030-01-01T00:00:00Z"),
                         ["1:ts:stale"])

    def test_R3_epoch_constant_is_right(self):
        self.assertEqual(E.parse_date(make_fixtures.NOW), make_fixtures.NOW_EPOCH)


class TestBoundaryAndHostile(unittest.TestCase):
    def test_R4_boundary_cases(self):
        r = checks.boundary(E)
        self.assertTrue(r.ok, r.actual)
        self.assertGreater(len(checks.BOUNDARY_CASES), 30)

    def test_R5_hostile_inputs(self):
        r = checks.hostile(E)
        self.assertTrue(r.ok, r.actual)

    def test_R5_cli_never_prints_a_traceback(self):
        r = checks.cli_check(os.path.join(ROOT, "dcg.py"))
        self.assertTrue(r.ok, r.actual)

    def test_R5_unknown_argument_exits_2_on_every_command(self):
        for script in ("dcg.py", "verify.py", "make_fixtures.py"):
            rc, out = run([os.path.join(ROOT, script), "--bogus"])
            self.assertEqual(rc, 2, (script, out))
            self.assertIn("usage", out)


class TestVerify(unittest.TestCase):
    def test_R6_verify_green(self):
        rc, out = verify_once()
        self.assertEqual(rc, 0, out)
        self.assertTrue(re.fullmatch(r"VERIFY ([0-9]+)/\1", out.rstrip("\n").splitlines()[-1]), out)

    def test_R6_zero_tests_fails(self):
        d = os.path.join(ROOT, ".tmp", "zero")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "test_none.py")
        with open(path, "w") as f:
            f.write("import unittest\nif __name__ == '__main__':\n    unittest.main()\n")
        r = checks.run_tests(path, os.path.join(ROOT, "dcg.py"))
        self.assertFalse(r.ok)
        self.assertIn("0 tests", r.actual)

    def test_R6_verify_exits_1_on_a_miss(self):
        d = os.path.join(ROOT, ".tmp", "miss")
        os.makedirs(d, exist_ok=True)
        src = open(os.path.join(ROOT, "dcg.py")).read()
        bad = mutants.apply_edit(src, '"column_removed": True,', '"column_removed": False,')
        path = os.path.join(d, "dcg.py")
        with open(path, "w") as f:
            f.write(bad)
        rc, out = run([os.path.join(ROOT, "verify.py")], {"DCG_ENGINE": path})
        self.assertEqual(rc, 1, out)
        self.assertNotRegex(out.rstrip("\n").splitlines()[-1], r"^VERIFY ([0-9]+)/\1$")


class TestEveryTestFileRuns(unittest.TestCase):
    def test_R6_verify_runs_every_test_file_except_test_spec(self):
        on_disk = sorted(f for f in os.listdir(os.path.join(ROOT, "tests"))
                         if f.startswith("test_") and f.endswith(".py"))
        self.assertIn("test_spec.py", on_disk)
        self.assertGreater(len(on_disk), 2)
        self.assertEqual([os.path.basename(p) for p in checks.test_files()],
                         [f for f in on_disk if f != "test_spec.py"])
        r = checks.run_all_tests(os.path.join(ROOT, "dcg.py"))
        self.assertTrue(r.ok, r.actual)
        self.assertIn("in %d files" % (len(on_disk) - 1), r.actual)

    def test_R6_ci_runs_every_test_file_and_verify(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml")) as f:
            ci = f.read()
        discover = 'unittest discover -s tests -p "test_*.py"' in ci
        for f in sorted(os.listdir(os.path.join(ROOT, "tests"))):
            if f.startswith("test_"):
                self.assertTrue(discover or f in ci, f)
        self.assertIn("verify.py", ci)


class TestMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = mutants.run(os.path.join(ROOT, ".tmp", "mutants"), os.path.join(ROOT, "dcg.py"))

    def test_R7_control_passes(self):
        self.assertTrue(self.report.control_ok, self.report.control_failing)

    def test_R7_every_mutant_killed_by_its_named_check(self):
        self.assertGreater(len(self.report.mutants), 40)
        for m in self.report.mutants:
            self.assertTrue(m.killed, (m.name, m.failing))
            self.assertIn(m.expected, m.failing, m.name)

    def test_R7_covers_each_class_rule_limit_and_enum_value(self):
        names = [m.name for m in self.report.mutants]
        for cls in make_fixtures.BREAKING:
            self.assertIn("severity_" + cls, names)
        for rule in checks.ALL_RULES:
            self.assertIn("rule_off_" + rule, names)
        for limit in ("min", "max", "stale"):
            for tag in ("tighter_exclusive", "tighter_one_step", "looser_exclusive", "looser_one_step"):
                self.assertIn("diff_%s_%s" % (limit, tag), names)
            self.assertIn("data_%s_exclusive" % limit, names)
            self.assertIn("data_%s_one_step_loose" % limit, names)
        for v in ("new", "active", "closed"):
            self.assertIn("data_enum_drops_" + v, names)

    def test_R7_noop_and_ambiguous_edits_are_rejected(self):
        src = open(os.path.join(ROOT, "dcg.py")).read()
        with self.assertRaises(ValueError):
            mutants.apply_edit(src, "SEVERITY", "SEVERITY")
        with self.assertRaises(ValueError):
            mutants.apply_edit(src, "return", "return ")
        with self.assertRaises(ValueError):
            mutants.apply_edit(src, "zzz not in source zzz", "x")

    def test_R7_every_edit_changes_the_source(self):
        src = open(os.path.join(ROOT, "dcg.py")).read()
        for name, old, new, _ in mutants.MUTANTS:
            self.assertNotEqual(mutants.apply_edit(src, old, new), src, name)


class TestFixtures(unittest.TestCase):
    def test_R8_files_equal_seeded_generator(self):
        r = checks.fixture_files_check()
        self.assertTrue(r.ok, r.actual)

    def test_R8_generator_is_deterministic(self):
        self.assertEqual(make_fixtures.build(), make_fixtures.build())

    def test_R8_one_pair_per_change_class(self):
        seen = set()
        for line in open(os.path.join(ROOT, "fixtures", "diff_cases.tsv")):
            for c in line.rstrip("\n").split("\t")[4].split(","):
                seen.add(c.split("@")[0])
        self.assertEqual(sorted(seen - {"-"}), sorted(checks.ALL_CLASSES))


def readme():
    return open(os.path.join(ROOT, "README.md")).read()


class TestReadme(unittest.TestCase):
    def test_R9_title_and_proves_line(self):
        lines = readme().splitlines()
        self.assertEqual(lines[0], "# data-contracts-gate")
        self.assertEqual(lines[1], "")
        self.assertTrue(lines[2].startswith("Shows: "))

    def test_R9_results_block_equals_verify_output(self):
        _, out = verify_once()
        text = readme()
        head = "## Results\n\n```\n"
        i = text.index(head) + len(head)
        j = text.index("\n```", i)
        self.assertEqual(text[i:j], out.rstrip("\n"))

    def test_R9_synthetic_said_once(self):
        self.assertEqual(readme().lower().count("synthetic"), 1)

    def test_R9_says_it_is_not_the_standard_and_lists_what_is_not_checked(self):
        text = readme()
        self.assertIn("not an implementation of the Open Data Contract Standard", text)
        self.assertIn("## What is not checked", text)

    def test_R9_every_prose_figure_appears_in_verify_output(self):
        _, out = verify_once()
        text = re.sub(r"```.*?```", "", readme(), flags=re.S)
        text = re.sub(r"<!--.*?-->|`[^`\n]+`", "", text)  # comments and inline commands are not prose figures
        text = re.sub(r"Python [0-9]+\.[0-9]+ or newer", "", text)  # pinned against ci.yml below
        figures = set(re.findall(r"[0-9]+", text))
        allowed = set(re.findall(r"[0-9]+", out)) | {"0", "1", "2"}
        self.assertTrue(figures, "README states no figures")
        self.assertEqual(sorted(figures - allowed), [])

    def test_R9_python_version_line_matches_the_oldest_ci_version(self):
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml")) as f:
            matrix = re.search(r"python-version: \[(.*?)\]", f.read()).group(1)
        oldest = min(re.findall(r"[0-9]+\.[0-9]+", matrix), key=lambda v: tuple(map(int, v.split("."))))
        stated = re.findall(r"Python ([0-9]+\.[0-9]+) or newer", readme())
        self.assertEqual(stated, [oldest])

    def test_R9_no_marketing_words(self):
        text = readme().lower()
        for w in ["powerful", "robust", "seamless", "blazing", "cutting-edge", "world-class",
                  "best-in-class", "enterprise-grade", "production-grade", "state-of-the-art",
                  "revolutionary", "leverage", "game-chang"]:
            self.assertNotIn(w, text)


class TestRepoHygiene(unittest.TestCase):
    def files(self):
        out = []
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", ".tmp", "__pycache__")]
            out += [os.path.join(base, f) for f in files]
        return out

    def test_R10_only_ascii_in_every_file(self):
        files = self.files()
        self.assertGreater(len(files), 20)
        for f in files:
            with open(f, "rb") as fh:
                data = fh.read()
            try:
                data.decode("ascii")
            except UnicodeDecodeError:
                self.fail("non-ASCII byte in " + f)

    def test_R10_standard_library_only_and_no_network(self):
        stdlib = {"calendar", "collections", "copy", "importlib", "json", "math", "os", "random", "re",
                  "subprocess", "sys", "time", "unittest", "checks", "make_fixtures", "mutants",
                  "dcg", "verify"}
        banned = {"socket", "urllib", "http", "requests", "ftplib", "smtplib", "ssl", "asyncio"}
        seen = 0
        for f in self.files():
            if not f.endswith(".py"):
                continue
            seen += 1
            for m in re.findall(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", open(f).read(), re.M):
                self.assertNotIn(m, banned, f)
                self.assertIn(m, stdlib, (f, m))
        self.assertGreater(seen, 5)

    def test_R10_no_internal_names_in_repo(self):
        banned = ["obs" + "idian", "ic" + "m/", "dewater" + "mark", "fab" + "le", "op" + "us",
                  "son" + "net", "hai" + "ku", "cla" + "ude", "anthr" + "opic", "/Us" + "ers/",
                  "michael" + "puod", "co-auth" + "ored", "~" + "/."]
        seen = 0
        for f in self.files():
            text = open(f, errors="replace").read().lower()
            seen += 1
            for b in banned:
                self.assertNotIn(b.lower(), text, (f, b))
        self.assertGreater(seen, 8)


if __name__ == "__main__":
    unittest.main(verbosity=1)
