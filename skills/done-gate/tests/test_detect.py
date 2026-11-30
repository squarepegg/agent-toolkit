"""detect.py: draft gate entries from the commands a repo already defines. Detection only reads files.
Run: python3 tests/test_detect.py """
import contextlib, io, json, os, subprocess, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts")); sys.dont_write_bytecode = True
import detect

def repo(files, exe=()):
    d = tempfile.mkdtemp()
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "w") as fh: fh.write(text)
        if rel in exe: os.chmod(os.path.join(d, rel), 0o755)
    return d

SH = "#!/bin/sh\nexit 0\n"

def names(entry): return [c["name"] for c in entry.get("checks", [])]

class Detect(unittest.TestCase):
    def test_node_scripts_package_manager_and_default_test_stub(self):
        pkg = json.dumps({"scripts": {"typecheck": "tsc", "test": "vitest"}, "devDependencies": {"eslint": "9"}})
        e = detect.detect(repo({"package.json": pkg, "pnpm-lock.yaml": ""}))
        self.assertEqual(e["checks"], [{"name": "typecheck", "cmd": ["pnpm", "run", "typecheck"]}, {"name": "test", "cmd": ["pnpm", "run", "test"]}])
        self.assertIn({"glob": "*.ts", "cmd": ["npx", "eslint", "{file}"]}, e["lint"])
        e = detect.detect(repo({"package.json": json.dumps({"scripts": {"test": "vitest"}})})); self.assertEqual(e["checks"][0]["cmd"], ["npm", "test"])
        stub = json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}}); self.assertEqual(detect.detect(repo({"package.json": stub})), {})

    def test_make_targets_fill_gaps_without_duplicating_node_checks(self):
        mk = "test:\n\tgo test\ncheck: test\nVAR := 1\nlint:\n\ttrue\n"
        self.assertEqual(names(detect.detect(repo({"Makefile": mk}))), ["test", "check"])               # lint is not a gate target; `VAR :=` is not a target
        pkg = json.dumps({"scripts": {"test": "jest"}}); self.assertEqual(names(detect.detect(repo({"package.json": pkg, "Makefile": mk}))), ["test", "check"])

    def test_go_cargo_swift_python(self):
        self.assertEqual(names(detect.detect(repo({"go.mod": "module x"}))), ["vet", "test"])
        self.assertEqual(names(detect.detect(repo({"Cargo.toml": ""}))), ["check", "test"])
        self.assertEqual(names(detect.detect(repo({"Package.swift": ""}))), ["build", "test"])
        e = detect.detect(repo({"pyproject.toml": "[tool.pytest.ini_options]\n[tool.ruff]\n[tool.mypy]\n"}))
        self.assertEqual(names(e), ["test", "typecheck"]); self.assertEqual(e["lint"], [{"glob": "*.py", "cmd": ["ruff", "check", "{file}"]}])

    def test_unrecognised_repo_and_malformed_package_json_yield_nothing(self):
        self.assertEqual(detect.detect(repo({"README.md": "x"})), {}); self.assertEqual(detect.detect(repo({"package.json": "{not json"})), {})

    def test_cli_prints_a_draft_that_parses_and_refuses_nothing_recognised(self):
        d = repo({"go.mod": "module x"}); r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "detect.py"), d], capture_output=True, text=True)
        import yaml; doc = yaml.safe_load(r.stdout); self.assertEqual(r.returncode, 0); self.assertEqual(names(doc["repos"][os.path.basename(d)]), ["vet", "test"])
        self.assertEqual(subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "detect.py"), repo({"x": "y"})], capture_output=True).returncode, 1)

class Manifests(unittest.TestCase):
    def pkg(self, scripts=None, files=None, **kw): return repo({"package.json": json.dumps({"scripts": scripts or {}, **kw}), **(files or {})})

    def test_lockfile_picks_the_package_manager(self):
        for lock, pm in (("yarn.lock", "yarn"), ("bun.lock", "bun"), ("bun.lockb", "bun"), ("pnpm-lock.yaml", "pnpm")):
            self.assertEqual(detect.detect(self.pkg({"test": "x"}, {lock: ""}))["checks"][0]["cmd"], [pm, "run", "test"], lock)
        self.assertEqual(detect.detect(self.pkg({"test": "x"}))["checks"][0]["cmd"], ["npm", "test"])

    def test_typecheck_script_names_first_match_wins(self):
        for name in ("typecheck", "type-check", "tsc"): self.assertEqual(detect.detect(self.pkg({name: "x"}))["checks"], [{"name": "typecheck", "cmd": ["npm", "run", name]}], name)
        self.assertEqual(detect.detect(self.pkg({"type-check": "x", "tsc": "x"}))["checks"], [{"name": "typecheck", "cmd": ["npm", "run", "type-check"]}])

    def test_js_lint_prefers_biome_and_recognises_each_signal(self):
        globs = ["*.ts", "*.tsx", "*.js", "*.jsx", "*.mjs"]
        lint = lambda d: detect.detect(d).get("lint")
        self.assertEqual([r["glob"] for r in lint(self.pkg({"test": "x"}, devDependencies={"eslint": "9"}))], globs)
        self.assertEqual(lint(self.pkg({"test": "x"}, devDependencies={"eslint": "9", "@biomejs/biome": "1"}))[0]["cmd"], ["npx", "biome", "check", "{file}"])      # biome beats eslint
        self.assertEqual(lint(self.pkg({"test": "x"}, {"biome.json": "{}"}))[0]["cmd"][1], "biome")
        for cfg in ("eslint.config.js", ".eslintrc.json"): self.assertEqual(lint(self.pkg({"test": "x"}, {cfg: ""}))[0]["cmd"], ["npx", "eslint", "{file}"], cfg)
        self.assertIsNone(lint(self.pkg({"test": "x"})))
        self.assertEqual(lint(self.pkg({"test": "x"}, dependencies={"eslint": "9"}))[0]["cmd"][1], "eslint")                                                  # runtime deps count too

    def test_package_json_oddities_do_not_crash(self):
        for text in ("[]", '{"scripts": null, "dependencies": null, "devDependencies": null}', "{}"): self.assertEqual(detect.detect(repo({"package.json": text})), {}, text)

    def test_make_target_parsing(self):
        e = detect.detect(repo({"Makefile": ".PHONY: test\ntypecheck:\n\ttrue\ntest :\n\ttrue\nxtest:\n\ttrue\n"}))
        self.assertEqual(names(e), ["typecheck", "test"])                                   # `test :` (space) counts; `xtest` and `.PHONY` do not
        self.assertEqual(names(detect.detect(repo({"Makefile": "check := 1\ntest:=2\n"}))), [])                   # variable assignments are not targets
        self.assertEqual(names(detect.detect(repo({"Makefile": "\ttest:\n"}))), [])        # an indented recipe line is not a target
        self.assertEqual(detect.detect(repo({"Makefile": "check:\n\ttrue\n"}))["checks"][0], {"name": "check", "cmd": ["make", "check"]})

    def test_other_ecosystems_exact_commands(self):
        self.assertEqual(detect.detect(repo({"go.mod": ""}))["checks"], [{"name": "vet", "cmd": ["go", "vet", "./..."]}, {"name": "test", "cmd": ["go", "test", "./..."]}])
        self.assertEqual(detect.detect(repo({"Cargo.toml": ""}))["checks"], [{"name": "check", "cmd": ["cargo", "check"]}, {"name": "test", "cmd": ["cargo", "test"]}])
        self.assertEqual(detect.detect(repo({"Package.swift": ""}))["checks"], [{"name": "build", "cmd": ["swift", "build"]}, {"name": "test", "cmd": ["swift", "test"]}])
        self.assertEqual(detect.detect(repo({"pytest.ini": ""}))["checks"], [{"name": "test", "cmd": ["python3", "-m", "pytest", "-q"]}])
        self.assertEqual(detect.detect(repo({"tox.ini": "[pytest]\n"}))["checks"][0]["name"], "test")
        self.assertEqual(detect.detect(repo({"pyproject.toml": "[tool.mypy]\n"}))["checks"], [{"name": "typecheck", "cmd": ["python3", "-m", "mypy", "."]}])
        self.assertEqual(detect.detect(repo({"ruff.toml": ""}))["lint"], [{"glob": "*.py", "cmd": ["ruff", "check", "{file}"]}])
        self.assertEqual(detect.detect(repo({"pyproject.toml": "[tool.ruff.lint]\n"}))["lint"][0]["glob"], "*.py")
        self.assertEqual(detect.detect(repo({"pyproject.toml": "[project]\nname='x'\n"})), {})                    # a pyproject without pytest/ruff/mypy says nothing

    def test_manifest_notes_and_lint_only_repos(self):
        e, notes = detect.analyse(repo({"go.mod": ""})); self.assertEqual(notes, ["check vet: go vet ./...", "check test: go test ./..."])
        e, notes = detect.analyse(repo({"ruff.toml": ""})); self.assertNotIn("checks", e); self.assertIn("lint", e)                                       # lint alone is an entry; no empty checks key

class Scripts(unittest.TestCase):
    def test_scripts_the_docs_name_replace_manifest_guesses_and_args_are_stripped(self):
        files = {"AGENTS.md": "Run `scripts/host-test.sh <Class>` or `./scripts/check-spec.sh --update`.", "go.mod": "module x", "scripts/host-test.sh": SH, "scripts/check-spec.sh": SH}
        e, notes = detect.analyse(repo(files, exe=("scripts/host-test.sh", "scripts/check-spec.sh")))
        self.assertEqual(e["checks"], [{"name": "host-test", "cmd": ["scripts/host-test.sh"]}, {"name": "check-spec", "cmd": ["scripts/check-spec.sh"]}])   # go guesses dropped
        self.assertTrue(any("dropped manifest guesses" in n and "go vet" in n for n in notes)); self.assertTrue(any("host-test" in n and "AGENTS.md" in n for n in notes))

    def test_unusable_or_excluded_named_scripts_are_skipped(self):
        skipped = ("ci", "install-hooks", "gen-map", "setup-env", "release", "deploy", "publish", "clean-all")
        doc = " ".join(f"`scripts/{n}.sh`" for n in (*skipped, "missing", "noexec", "ok", "adir"))
        files = {"CLAUDE.md": doc, **{f"scripts/{n}.sh": SH for n in (*skipped, "noexec", "ok")}, "scripts/adir.sh/x": ""}
        d = repo(files, exe=tuple(f"scripts/{n}.sh" for n in (*skipped, "ok")))
        os.chmod(os.path.join(d, "scripts", "adir.sh"), 0o755)                              # an executable directory is not a script
        self.assertEqual(names(detect.detect(d)), ["ok"])                                    # excluded prefixes, missing file, non-executable and a directory are skipped

    def test_prose_mentions_without_backticks_are_not_declarations(self):
        files = {"AGENTS.md": "see scripts/prose.sh for details, and `something else` too", "scripts/prose.sh": SH}
        self.assertEqual(detect.detect(repo(files, exe=("scripts/prose.sh",))), {})

    def test_both_doc_files_naming_one_script_yield_one_check(self):
        files = {"AGENTS.md": "`scripts/a.sh`", "CLAUDE.md": "`scripts/a.sh` again", "scripts/a.sh": SH}
        self.assertEqual(names(detect.detect(repo(files, exe=("scripts/a.sh",)))), ["a"])

    def test_check_named_scripts_are_added_only_when_the_docs_name_none(self):
        files = {"go.mod": "module x", "scripts/check-all.sh": SH, "scripts/check-noexec.sh": SH, "scripts/deploy.sh": SH, "scripts/misc.sh": SH, "README.md": "x"}
        e, notes = detect.analyse(repo(files, exe=("scripts/check-all.sh", "scripts/deploy.sh", "scripts/misc.sh")))
        self.assertEqual(names(e), ["vet", "test", "check-all"])                              # alongside the go guesses; deploy/misc not check-like
        files["AGENTS.md"] = "`scripts/check-all.sh`"; e, notes = detect.analyse(repo(files, exe=("scripts/check-all.sh", "scripts/deploy.sh", "scripts/misc.sh")))
        self.assertEqual(names(e), ["check-all"])
        files = {"AGENTS.md": "`scripts/a.sh`", "scripts/a.sh": SH, "scripts/check-b.sh": SH}
        e, notes = detect.analyse(repo(files, exe=("scripts/a.sh", "scripts/check-b.sh")))
        self.assertEqual(names(e), ["a"]); self.assertTrue(any("not named by the docs" in n and "check-b.sh" in n for n in notes))   # reported, not added

    def test_script_discovery_details(self):
        files = {"AGENTS.md": "x `scripts/b.sh` y `scripts/a.sh --flag` z", "scripts/a.sh": SH, "scripts/b.sh": SH, "scripts/lint-x.sh": SH, "scripts/check.py": "", "scripts/notacheck.sh": SH}
        d = repo(files, exe=("scripts/a.sh", "scripts/b.sh", "scripts/lint-x.sh", "scripts/notacheck.sh", "scripts/check.py"))
        declared, named = detect.script_checks(d)
        self.assertEqual([c["name"] for c, _ in declared], ["b", "a"])                       # document order, not alphabetical
        self.assertEqual(declared[0][1], "scripts/b.sh <- AGENTS.md"); self.assertEqual([src for _, src in named], ["scripts/lint-x.sh (named like a check)"])   # check.py and notacheck.sh are not check scripts
        self.assertEqual(detect.script_checks(repo({"README.md": "x"})), ([], []))        # no scripts directory
        files = {"scripts/test-b.sh": SH, "scripts/check-a.sh": SH, "scripts/verify.sh": SH, "scripts/typecheck.sh": SH, "scripts/build.sh": SH, "scripts/host-test.sh": SH, "scripts/lint.sh": SH}
        self.assertEqual([c["name"] for c, _ in detect.script_checks(repo(files, exe=tuple(files)))[1]], sorted(n[:-3] for n in [f[8:] for f in files]))   # every prefix; sorted

    def test_notes_describe_what_was_dropped_and_added(self):
        files = {"AGENTS.md": "`scripts/a.sh` `scripts/check-q.sh`", "go.mod": "", "scripts/a.sh": SH, "scripts/check-q.sh": SH, "scripts/check-z.sh": SH}
        e, notes = detect.analyse(repo(files, exe=("scripts/a.sh", "scripts/check-q.sh", "scripts/check-z.sh")))
        self.assertEqual(notes, ["dropped manifest guesses in favour of scripts the docs name: go vet ./..., go test ./...", "check a: scripts/a.sh <- AGENTS.md",
                                 "check check-q: scripts/check-q.sh <- AGENTS.md", "present but not named by the docs (not added): scripts/check-z.sh"])     # check-q is declared, so not "unnamed"
        e, notes = detect.analyse(repo({"AGENTS.md": "`scripts/a.sh`", "scripts/a.sh": SH}, exe=("scripts/a.sh",))); self.assertEqual(notes, ["check a: scripts/a.sh <- AGENTS.md"])   # nothing dropped, nothing to report
        e, notes = detect.analyse(repo({"go.mod": "", "scripts/check-z.sh": SH}, exe=("scripts/check-z.sh",)))
        self.assertEqual(notes[-1], "check check-z: scripts/check-z.sh (named like a check)")

    def test_trial_in_process_covers_slow_timeout_and_missing_binary(self):
        def run_trial(cmds, **consts):
            for k, v in consts.items(): self.addCleanup(setattr, detect, k, getattr(detect, k)); setattr(detect, k, v)
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf): detect.trial(repo({}), {"checks": [{"name": f"c{i}", "cmd": c} for i, c in enumerate(cmds)]})
            return buf.getvalue()
        self.assertEqual((detect.TRIAL_CAP, detect.SLOW), (120, 60))                       # the documented limits (SKILL.md, --help)
        out = run_trial([["true"]], SLOW=-1); self.assertIn("pass", out); self.assertIn("SLOW (>-1s)", out)             # slow pass is flagged
        self.assertNotIn("SLOW", run_trial([["true"]], SLOW=60))
        self.assertNotIn("SLOW", run_trial([["false"]], SLOW=-1)); self.assertIn("FAIL (exit 1)", run_trial([["false"]], SLOW=-1))   # a failure is not "slow"
        out = run_trial([["sleep", "5"]], TRIAL_CAP=1); self.assertIn("FAIL (over 1s: too slow for a stop gate)", out)
        self.assertIn("FAIL (", run_trial([["no-such-binary-xyz"]])); self.assertEqual(run_trial([]), "")

    def test_cli_output_shape(self):
        d = repo({"go.mod": ""}); script = os.path.join(ROOT, "scripts", "detect.py")
        r = subprocess.run([sys.executable, script, "--trial", d], capture_output=True, text=True)           # flags may come before the directory
        self.assertTrue(r.stdout.startswith("# DRAFT: review, then merge into your trusted gates.yaml\nrepos:\n  "))
        self.assertIn("- name: vet", r.stdout); self.assertLess(r.stdout.index("name: vet"), r.stdout.index("cmd: [go, vet, ./...]"))   # key order kept, short lists inline
        self.assertIn("# check vet: go vet ./...", r.stderr); self.assertNotIn("# check", r.stdout)
        r = subprocess.run([sys.executable, script], capture_output=True, text=True, cwd=d); self.assertIn("vet", r.stdout)   # no argument = current directory
        r = subprocess.run([sys.executable, script, repo({"x": "y"})], capture_output=True, text=True); self.assertEqual(r.stdout, ""); self.assertIn("nothing recognised", r.stderr)

    def test_trial_reports_pass_fail_and_seconds_on_stderr(self):
        files = {"AGENTS.md": "`scripts/good.sh` `scripts/bad.sh`", "scripts/good.sh": SH, "scripts/bad.sh": "#!/bin/sh\nexit 4\n"}
        d = repo(files, exe=("scripts/good.sh", "scripts/bad.sh"))
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "detect.py"), d, "--trial"], capture_output=True, text=True)
        self.assertRegex(r.stderr, r"trial good: pass, \d+s"); self.assertRegex(r.stderr, r"trial bad: FAIL \(exit 4\), \d+s"); self.assertEqual(r.returncode, 0)
        self.assertNotIn("trial", subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "detect.py"), d], capture_output=True, text=True).stderr)   # no run without --trial

if __name__ == "__main__":
    unittest.main()
