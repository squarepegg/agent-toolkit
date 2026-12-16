#!/usr/bin/env python3
"""Tests for scripts/trace.py: real files in a temp repo, no mocks. python3 tests/test_trace.py"""
import os, subprocess, sys, tempfile, textwrap, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.environ.get("SPEC_FIRST_SCRIPTS") or os.path.join(HERE, "..", "scripts")
TRACE, SPEC_PY = os.path.join(SCRIPTS, "trace.py"), os.path.join(SCRIPTS, "spec.py")

SPEC = textwrap.dedent('''\
    # Release

    Status: draft

    ## Goal
    Releases are safe.

    ## Decisions
    - D1: Tags are signed (confirmed)
    - D2: Notes are generated (assumed)

    ## Requirements
    - R1: [always] Every release has a tag before it is published
    - R2: [judgment] Release notes read well
    - R3: [never] A release is published from a dirty tree
    - R4: Old releases stay downloadable

    ## Edge cases
    - E1: [always] A failed publish leaves no tag -> the tag step is retried

    ## Out of scope
    - Rollbacks

    ## Checks
    - C1 [R1]: `bash scripts/check-tag.sh` -> exit 0; stdout contains "tagged"
    - C2 [R2]: manual: read the notes -> see: they are clear
    - C3 [R3]: manual: try a dirty publish -> see: it refuses
    - C4 [R4, E1]: `bash scripts/check-old.sh` -> exit 0; stdout contains "ok"

    ## Deviations
    ''')


def sh(cwd, *a):
    return subprocess.run(a, cwd=cwd, capture_output=True, text=True)


def put(root, rel, text):
    p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


class Trace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.repo = os.path.join(self.tmp.name, "repo"); os.makedirs(self.repo)
        put(self.repo, "specs/r.md", SPEC); put(self.repo, "scripts/check-tag.sh", "echo tagged"); put(self.repo, "scripts/check-old.sh", "echo ok")

    def tearDown(self):
        self.tmp.cleanup()

    def run_trace(self, *extra, spec="specs/r.md"):
        p = sh(self.repo, sys.executable, TRACE, spec, "--repo", ".", *extra)
        return p.returncode, p.stdout, p.stderr

    def ci(self, *cmds):
        put(self.repo, ".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n" + "".join("      - run: %s\n" % c for c in cmds))

    def test_enforcement_table(self):
        both = ["bash scripts/check-tag.sh", "bash  scripts/check-old.sh"]          # extra space: matching ignores whitespace
        cases = [  # name, setup, expected exit, text in output
            ("nothing runs the checks", lambda: None, 1, "R1 [always]: C1 is not found in any gate"),
            ("workflow runs both", lambda: self.ci(*both), 1, "R3 [never]: no command check covers it"),   # R3 is manual-only: still unenforced
            ("only the tag check runs", lambda: self.ci(both[0]), 1, "E1 [always]: C4 is not found"),
        ]
        for name, setup, want, text in cases:
            with self.subTest(name):
                self.tearDown(); self.setUp(); setup()
                code, out, _ = self.run_trace(); self.assertEqual(code, want, out); self.assertIn(text, out)

    def test_fully_enforced_spec_passes_and_names_where(self):
        put(self.repo, "specs/r.md", SPEC.replace("- R3: [never] A release", "- R3: [judgment] A release").replace(
            "C3 [R3]: manual: try a dirty publish -> see: it refuses", "C3 [R3]: `bash scripts/check-tag.sh` -> exit 0; stdout contains \"tagged\""))
        self.ci("bash scripts/check-tag.sh", "bash scripts/check-old.sh")
        code, out, _ = self.run_trace(); self.assertEqual(code, 0, out)
        self.assertIn("R1 [always]: C1 found in .github/workflows/ci.yml", out)
        self.assertIn("2 mandatory", out)

    def test_gate_config_outside_the_repo_counts_via_gates(self):
        gates = os.path.join(self.tmp.name, "gates.yaml"); put(self.tmp.name, "gates.yaml", "checks:\n  - cmd: [bash, scripts/check-tag.sh]\n")
        # a done-gate style argv list does not contain the command string; the script path does, which is the key
        code, out, _ = self.run_trace("--gates", gates)
        self.assertIn("R1 [always]: C1 found in " + gates, out)
        self.assertIn("E1 [always]: C4 is not found", out)

    def test_matching_rules_for_the_command(self):
        spec = SPEC.replace("- R3: [never] A release", "- R3: [judgment] A release").replace(
            "C3 [R3]: manual: try a dirty publish -> see: it refuses", "C3 [R3]: `bash scripts/check-tag.sh` -> exit 0; stdout contains \"tagged\"").replace(
            "`bash scripts/check-tag.sh` -> exit 0; stdout contains \"tagged\"\n- C2", "`bash ./scripts/check-tag.sh` -> exit 0; stdout contains \"tagged\"\n- C2").replace(
            "`bash scripts/check-old.sh` -> exit 0", "`make verify` -> exit 0")
        put(self.repo, "specs/r.md", spec)
        self.ci("bash scripts/check-tag.sh", "make   verify")        # "./" and runs of spaces do not defeat the match; a bare command is matched whole
        code, out, _ = self.run_trace(); self.assertEqual(code, 0, out)
        self.assertIn("E1 [always]: C4 found in", out)

    def test_a_longer_target_does_not_satisfy_a_shorter_command(self):
        spec = SPEC.replace("- R3: [never] A release", "- R3: [judgment] A release").replace(
            "C3 [R3]: manual: try a dirty publish -> see: it refuses", "C3 [R3]: `bash scripts/check-tag.sh` -> exit 0; stdout contains \"tagged\"").replace(
            "`bash scripts/check-old.sh` -> exit 0", "`make verify` -> exit 0")
        put(self.repo, "specs/r.md", spec)
        self.ci("bash scripts/check-tag.sh", "make verify-docs")
        code, out, _ = self.run_trace(); self.assertEqual(code, 1, out); self.assertIn("E1 [always]: C4 is not found", out)
        self.ci("bash scripts/check-tag.sh", "make verify-docs && make verify")
        self.assertEqual(self.run_trace()[0], 0)

    def test_package_patterns_and_test_selectors_are_not_missing_files(self):
        spec = SPEC.replace("`bash scripts/check-old.sh` -> exit 0", "`go test ./...` -> exit 0").replace(
            "`bash scripts/check-tag.sh` -> exit 0", "`python -m pytest tests/test_a.py::test_case` -> exit 0")
        put(self.repo, "specs/r.md", spec); put(self.repo, "tests/test_a.py", "# @spec R1\n")
        self.ci("python -m pytest tests/test_a.py::test_case", "go test ./...")
        code, out, _ = self.run_trace(); self.assertNotIn("does not exist", out)
        os.remove(os.path.join(self.repo, "tests", "test_a.py"))
        self.assertIn("names tests/test_a.py, which does not exist", self.run_trace()[1])   # the selector still checks the real file

    def spec_with(self, cmd, cid="C4"):
        old = {"C4": "`bash scripts/check-old.sh` -> exit 0", "C1": "`bash scripts/check-tag.sh` -> exit 0"}[cid]
        return SPEC.replace("- R3: [never] A release", "- R3: [judgment] A release").replace(
            "C3 [R3]: manual: try a dirty publish -> see: it refuses", "C3 [R3]: `bash scripts/check-tag.sh` -> exit 0; stdout contains \"tagged\"").replace(
            old, "`%s` -> exit 0" % cmd)

    def test_a_colon_suffixed_script_is_another_command(self):
        put(self.repo, "specs/r.md", self.spec_with("npm run test"))
        self.ci("bash scripts/check-tag.sh", "npm run test:unit")
        self.assertIn("E1 [always]: C4 is not found", self.run_trace()[1])
        self.ci("bash scripts/check-tag.sh", "npm run test")
        self.assertEqual(self.run_trace()[0], 0)

    def test_commented_out_commands_are_not_enforcement(self):
        put(self.repo, "specs/r.md", self.spec_with("make verify"))
        put(self.repo, ".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n      - run: bash scripts/check-tag.sh\n      # - run: make verify\n")
        self.assertIn("E1 [always]: C4 is not found", self.run_trace()[1])
        put(self.repo, ".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n      - run: bash scripts/check-tag.sh\n      - run: make verify  # the gate\n")
        self.assertEqual(self.run_trace()[0], 0)                                   # a trailing comment does not hide a real command

    def test_an_interpreter_path_is_not_the_check(self):
        put(self.repo, "specs/r.md", self.spec_with("/usr/bin/python3 scripts/check-old.py"))
        self.ci("bash scripts/check-tag.sh", "/usr/bin/python3 scripts/other.py")                   # same interpreter, a different script
        code, out, _ = self.run_trace()
        self.assertIn("E1 [always]: C4 is not found", out)
        self.assertIn("C4: command names scripts/check-old.py, which does not exist", out)           # the script, not the interpreter, is checked
        put(self.repo, "scripts/check-old.py", "print('ok')"); self.ci("bash scripts/check-tag.sh", "/usr/bin/python3 scripts/check-old.py")
        self.assertEqual(self.run_trace()[0], 0)

    def test_the_selector_and_arguments_are_part_of_the_command(self):
        put(self.repo, "specs/r.md", self.spec_with("python -m pytest tests/test_release.py::test_tag")); put(self.repo, "tests/test_release.py", "")
        self.ci("bash scripts/check-tag.sh", "python -m pytest tests/test_release.py::test_notes")
        self.assertIn("E1 [always]: C4 is not found", self.run_trace()[1])                           # a different test in the same file
        self.ci("bash scripts/check-tag.sh", "python -m pytest tests/test_release.py::test_tag -q")  # extra trailing arguments are fine
        self.assertEqual(self.run_trace()[0], 0)

    def test_done_gate_argv_lists_match_the_command(self):
        put(self.repo, "specs/r.md", self.spec_with("make verify"))
        gates = os.path.join(self.tmp.name, "gates.yaml")
        put(self.tmp.name, "gates.yaml", "checks:\n  - cmd: [make, verify]\n  - cmd: [bash, scripts/check-tag.sh]\n")
        code, out, _ = self.run_trace("--gates", gates); self.assertEqual(code, 0, out)
        put(self.tmp.name, "gates.yaml", "checks:\n  - cmd: [make, verify-docs]\n  - cmd: [bash, scripts/check-tag.sh]\n")
        self.assertIn("E1 [always]: C4 is not found", self.run_trace("--gates", gates)[1])
        put(self.repo, "specs/r.md", self.spec_with("scripts/check-old.sh"))                          # a single-entry list: [scripts/check-old.sh]
        put(self.tmp.name, "gates.yaml", "checks:\n  - cmd: [scripts/check-old.sh]\n  - cmd: [bash, scripts/check-tag.sh]\n")
        self.assertEqual(self.run_trace("--gates", gates)[0], 0)

    def test_spec_parse_errors_fail_the_audit(self):
        put(self.repo, "specs/r.md", SPEC.replace("- R4: Old releases stay downloadable", "- R4 Old releases stay downloadable"))
        code, out, _ = self.run_trace()
        self.assertEqual(code, 1, out); self.assertIn("ERROR   spec: Requirements: line is not", out)

    def test_mandatory_with_only_a_manual_check_is_an_error(self):
        code, out, _ = self.run_trace(); self.assertIn("R3 [never]: no command check covers it", out)
        self.assertIn("R3: covered only by manual checks (C3)", out); self.assertIn("R2: covered only by manual checks (C2)", out)  # warning for judgment too

    def test_untagged_and_require_tags(self):
        self.ci("bash scripts/check-tag.sh", "bash scripts/check-old.sh")
        code, out, _ = self.run_trace(); self.assertNotIn("R4: untagged", out); self.assertIn("1 untagged", out)
        code, out, _ = self.run_trace("--require-tags"); self.assertEqual(code, 1); self.assertIn("R4: untagged", out)
        self.assertNotIn("R1: untagged", out)

    def test_missing_script_is_an_error(self):
        os.remove(os.path.join(self.repo, "scripts", "check-old.sh"))
        code, out, _ = self.run_trace(); self.assertIn("C4: command names scripts/check-old.sh, which does not exist", out)

    def test_test_citations(self):
        put(self.repo, "tests/test_a.py", "# @spec R1, E1\n# @spec R9\n")
        put(self.repo, "tests/test_b.py", "# @spec R2\n# mentions R4 without the tag\n")
        code, out, _ = self.run_trace("--tests", "tests/**")
        self.assertIn("R9: cited in tests/test_a.py but not in the spec (stale)", out)
        self.assertIn("R3: no test cites it", out); self.assertIn("R4: no test cites it", out)
        self.assertNotIn("R1: no test cites it", out); self.assertNotIn("E1: no test cites it", out); self.assertNotIn("R2: no test cites it", out)
        code, out, _ = self.run_trace("--tests", "nothing/**"); self.assertIn("--tests matched no readable file", out)
        code, out, _ = self.run_trace(); self.assertNotIn("no test cites", out)          # not scanning unless asked

    def test_assumed_decisions_and_strict(self):
        self.ci("bash scripts/check-tag.sh", "bash scripts/check-old.sh")
        put(self.repo, "specs/r.md", SPEC.replace("- R3: [never] A release", "- R3: [judgment] A release"))
        code, out, _ = self.run_trace(); self.assertEqual(code, 0, out)
        self.assertIn("D2 (assumed): no human confirmed it", out); self.assertNotIn("D1 (assumed)", out)
        self.assertEqual(self.run_trace("--strict")[0], 1)                                  # warnings fail under --strict

    def test_tags_do_not_break_the_spec_linter(self):
        p = sh(self.repo, sys.executable, SPEC_PY, "lint", "specs/r.md")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_unreadable_spec_and_determinism(self):
        self.assertEqual(self.run_trace(spec="specs/none.md")[0], 2)
        a, b = self.run_trace("--tests", "tests/**"), self.run_trace("--tests", "tests/**")
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
