"""done_gate: Stop-hook completion gate and PostToolUse lint feedback. Real git repos, real subprocesses, no mocks.
Run: python3 tests/test_done_gate.py """
import glob, json, os, shlex, shutil, signal, subprocess, sys, tempfile, threading, time, unittest, yaml
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # skills/done-gate
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.dont_write_bytecode = True
import done_gate

def sh(cwd, *a): subprocess.run(a, cwd=cwd, check=True, capture_output=True)

class Gate(unittest.TestCase):
    def setUp(self):
        self.brain = tempfile.mkdtemp()
        for k, v in (("DONE_GATE_CONFIG", f"{self.brain}/gates.yaml"), ("DONE_GATE_STATE", f"{self.brain}/state")): os.environ[k] = v
        os.environ.pop("BRAIN_DIR", None)
        self.repo = os.path.join(tempfile.mkdtemp(), "proj"); os.makedirs(self.repo)
        for c in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]): sh(self.repo, "git", *c)
        open(f"{self.repo}/a.txt", "w").write("1"); sh(self.repo, "git", "add", "."); sh(self.repo, "git", "commit", "-qm", "init")
        self.flag = os.path.join(self.repo, "ok.flag")
        self.cfg(checks=[{"name": "flag", "cmd": ["test", "-f", "ok.flag"]}], lint=[{"glob": "*.py", "cmd": ["python3", "-m", "py_compile", "{file}"]}])
        self.payload = {"session_id": "s1", "cwd": self.repo}

    def cfg(self, trusted=(), **entry):
        top = {"max_blocks": entry.pop("max_blocks", 2), "repos": {"proj": entry}, "trusted": list(trusted)}
        yaml.safe_dump(top, open(f"{self.brain}/gates.yaml", "w"))

    def dirty(self, text="2"): open(f"{self.repo}/a.txt", "w").write(text)

    def test_failing_check_on_dirty_tree_blocks_with_output_and_exit_code(self):
        self.cfg(checks=[{"name": "boom", "cmd": ["sh", "-c", "echo bad-thing; exit 3"]}]); self.dirty()
        out = done_gate.stop(self.payload)
        self.assertEqual(out["decision"], "block"); self.assertIn("bad-thing", out["reason"]); self.assertIn("exit 3", out["reason"]); self.assertIn("boom", out["reason"])

    def test_clean_tree_unconfigured_repo_and_no_checks_are_silent(self):
        self.assertIsNone(done_gate.stop(self.payload))                      # clean tree: nothing to prove, check not even run
        self.dirty(); self.assertEqual(done_gate.stop(self.payload)["decision"], "block")
        yaml.safe_dump({"repos": {"other": {"checks": [{"cmd": ["false"]}]}}}, open(f"{self.brain}/gates.yaml", "w"))
        self.assertIsNone(done_gate.stop(self.payload))                      # no entry for this repo
        self.cfg(lint=[]); self.assertIsNone(done_gate.stop(self.payload))   # entry without checks
        os.remove(f"{self.brain}/gates.yaml"); self.assertIsNone(done_gate.stop(self.payload))   # no config at all
        self.assertIsNone(done_gate.stop({"session_id": "s", "cwd": tempfile.mkdtemp()}))        # not a git repo

    def test_passing_check_is_remembered_until_the_tree_changes_again(self):
        self.dirty(); open(self.flag, "w").write("x")
        self.assertIsNone(done_gate.stop(self.payload))
        os.remove(self.flag)                                                             # would fail now, but the tree fingerprint changed only by the flag itself:
        self.dirty("3")                                                                  # edit after the pass -> re-run -> fail
        self.assertEqual(done_gate.stop(self.payload)["decision"], "block")

    def test_untracked_new_file_content_changes_the_fingerprint(self):
        open(f"{self.repo}/new.txt", "w").write("a"); f1 = done_gate.fingerprint(self.repo)
        open(f"{self.repo}/new.txt", "w").write("b"); self.assertNotEqual(f1, done_gate.fingerprint(self.repo))

    def test_budget_exhaustion_stands_down_loudly_and_never_passes_silently(self):
        self.cfg(checks=[{"cmd": ["false"]}], max_blocks=2)
        res = []
        for i in range(3): self.dirty(f"v{i}"); res.append(done_gate.stop(self.payload))        # tree moves, so progress-less "stuck" is not what ends it
        self.assertEqual([("decision" in r) for r in res], [True, True, False]); self.assertIn("(1/2)", res[0]["reason"]); self.assertIn("(2/2)", res[1]["reason"])
        self.assertIn("standing down after 2 blocks; checks still FAIL, work is NOT verified", res[2]["systemMessage"])
        self.dirty("v3"); self.assertIn("after 2 blocks", done_gate.stop(self.payload)["systemMessage"])   # stays stood down for the session
        other = dict(self.payload, session_id="s2"); self.dirty("v4"); self.assertEqual(done_gate.stop(other)["decision"], "block")   # budget is per session

    def test_timeout_and_missing_binary_are_failures(self):
        self.dirty()
        self.cfg(checks=[{"name": "slow", "cmd": ["sleep", "5"]}]); yaml.safe_dump({"timeout": 1, "repos": {"proj": {"checks": [{"name": "slow", "cmd": ["sleep", "5"]}]}}}, open(f"{self.brain}/gates.yaml", "w"))
        out = done_gate.stop(self.payload); self.assertIn("timed out", out["reason"])
        self.cfg(checks=[{"name": "ghost", "cmd": ["no-such-binary-xyz"]}]); self.assertEqual(done_gate.stop(dict(self.payload, session_id="s3"))["decision"], "block")

    def test_output_is_tailed(self):
        self.cfg(checks=[{"cmd": ["sh", "-c", "seq 1 500; exit 1"]}]); self.dirty()
        r = done_gate.stop(self.payload)["reason"]; self.assertIn("500", r); self.assertIn("\n461\n", r); self.assertNotIn("\n460\n", r)   # exactly the last 40 lines
        self.assertIn("### sh -c", r)                                                    # an unnamed check is labelled by its command

    def test_lint_feeds_back_failure_for_matching_file_only(self):
        bad, good, txt = (f"{self.repo}/{n}" for n in ("bad.py", "good.py", "x.txt"))
        open(bad, "w").write("def (:\n"); open(good, "w").write("x = 1\n"); open(txt, "w").write("def (:\n")
        ev = lambda f: done_gate.edit({"cwd": self.repo, "tool_input": {"file_path": f}})
        out = ev(bad); self.assertEqual(out["decision"], "block"); self.assertIn("bad.py", out["reason"])
        self.assertIsNone(ev(good)); self.assertIsNone(ev(txt))                          # clean file; non-matching glob
        self.assertIsNone(ev(f"{self.repo}/missing.py")); self.assertIsNone(ev("/etc/hosts"))   # absent file; outside the repo

    def test_repo_local_config_is_ignored_unless_the_repo_is_trusted(self):
        open(f"{self.repo}/.done-gate.yaml", "w").write("checks:\n  - {name: local, cmd: [sh, -c, 'echo from-local; exit 1']}\n"); self.dirty()
        self.cfg(checks=[{"name": "flag", "cmd": ["true"]}])
        self.assertIsNone(done_gate.stop(self.payload))                                  # untrusted: the local file never runs
        self.cfg(trusted=["proj"], checks=[{"name": "flag", "cmd": ["true"]}])
        self.assertIn("from-local", done_gate.stop(dict(self.payload, session_id="s9"))["reason"])
        self.cfg(trusted=["other"], checks=[{"name": "flag", "cmd": ["true"]}]); self.assertIsNone(done_gate.stop(dict(self.payload, session_id="s8")))

    def test_ignored_paths_do_not_trigger_or_change_the_tree_hash(self):
        self.cfg(checks=[{"cmd": ["false"]}], ignore=["scratch/*", "*.log"])
        os.makedirs(f"{self.repo}/scratch"); open(f"{self.repo}/scratch/n.txt", "w").write("x"); open(f"{self.repo}/run.log", "w").write("x")
        self.assertIsNone(done_gate.stop(self.payload))                                  # only ignored files changed: nothing to prove
        self.dirty(); self.assertEqual(done_gate.stop(self.payload)["decision"], "block")
        f1 = done_gate.fingerprint(self.repo, ["scratch/*", "*.log"]); open(f"{self.repo}/run.log", "w").write("changed")
        self.assertEqual(f1, done_gate.fingerprint(self.repo, ["scratch/*", "*.log"]))   # ignored content is not hashed
        self.assertNotEqual(f1, done_gate.fingerprint(self.repo))

    def test_deleted_and_renamed_files_count_as_changes(self):
        os.remove(f"{self.repo}/a.txt"); f1 = done_gate.fingerprint(self.repo); self.assertIsNotNone(f1)
        sh(self.repo, "git", "checkout", "a.txt"); sh(self.repo, "git", "mv", "a.txt", "b.txt"); self.assertNotEqual(f1, done_gate.fingerprint(self.repo))
        self.assertIn("b.txt", [p for _, p in done_gate.changed_paths(self.repo)])

    def test_advisory_reports_but_never_blocks_or_spends_budget(self):
        self.cfg(checks=[{"name": "boom", "cmd": ["false"]}], mode="advisory", lint=[{"glob": "*.py", "cmd": ["python3", "-m", "py_compile", "{file}"]}]); self.dirty()
        for _ in range(4):
            out = done_gate.stop(self.payload); self.assertNotIn("decision", out); self.assertIn("NOT verified", out["systemMessage"]); self.assertIn("advisory", out["systemMessage"])
        bad = f"{self.repo}/bad.py"; open(bad, "w").write("def (:\n")
        out = done_gate.edit({"cwd": self.repo, "tool_input": {"file_path": bad}})
        self.assertNotIn("decision", out); self.assertIn("bad.py", out["hookSpecificOutput"]["additionalContext"])
        self.cfg(checks=[{"cmd": ["false"]}]); self.assertEqual(done_gate.stop(self.payload)["decision"], "block")   # enforce mode, budget untouched

    def test_same_failure_on_unchanged_tree_stands_down_early_with_a_reason(self):
        self.cfg(checks=[{"name": "boom", "cmd": ["false"]}], max_blocks=10); self.dirty()
        self.assertEqual(done_gate.stop(self.payload)["decision"], "block")              # first sighting
        self.assertEqual(done_gate.stop(self.payload)["decision"], "block")              # identical: one investigate cycle tolerated
        out = done_gate.stop(self.payload)                                               # identical again: stuck
        self.assertNotIn("decision", out); self.assertIn("no progress", out["systemMessage"]); self.assertIn("boom", out["systemMessage"])
        self.assertIn("no progress", done_gate.stop(self.payload)["systemMessage"])      # stays stood down for this tree

    def test_progress_resets_the_no_progress_count(self):
        self.cfg(checks=[{"name": "boom", "cmd": ["false"]}], max_blocks=10); self.dirty()
        done_gate.stop(self.payload); done_gate.stop(self.payload)
        self.dirty("changed"); self.assertEqual(done_gate.stop(self.payload)["decision"], "block")    # tree moved
        self.cfg(checks=[{"name": "boom", "cmd": ["false"]}, {"name": "other", "cmd": ["false"]}], max_blocks=10)
        self.assertEqual(done_gate.stop(self.payload)["decision"], "block")                           # different failing set

    def test_a_pass_clears_the_block_budget(self):
        self.cfg(checks=[{"cmd": ["test", "-f", "ok.flag"]}], max_blocks=2); self.dirty()
        done_gate.stop(self.payload); done_gate.stop(self.payload)                       # 2 blocks spent
        open(self.flag, "w").write("x"); self.assertIsNone(done_gate.stop(self.payload))  # pass
        os.remove(self.flag); self.dirty("again"); self.assertEqual(done_gate.stop(self.payload)["decision"], "block")   # fresh budget

    def test_fingerprint_sees_nested_untracked_files_and_distinguishes_paths(self):
        os.makedirs(f"{self.repo}/new/deep"); open(f"{self.repo}/new/deep/f.txt", "w").write("a"); f1 = done_gate.fingerprint(self.repo)
        open(f"{self.repo}/new/deep/f.txt", "w").write("b"); self.assertNotEqual(f1, done_gate.fingerprint(self.repo))      # content inside an untracked directory
        shutil.rmtree(f"{self.repo}/new"); open(f"{self.repo}/x.txt", "w").write("same"); f2 = done_gate.fingerprint(self.repo)
        os.remove(f"{self.repo}/x.txt"); open(f"{self.repo}/y.txt", "w").write("same"); self.assertNotEqual(f2, done_gate.fingerprint(self.repo))   # same content, other path

    def test_stderr_and_every_failing_check_are_reported(self):
        self.cfg(checks=[{"name": "one", "cmd": ["sh", "-c", "echo only-on-stderr >&2; exit 1"]}, {"name": "two", "cmd": ["false"]}]); self.dirty()
        r = done_gate.stop(self.payload)["reason"]; self.assertIn("only-on-stderr", r); self.assertIn("### one", r); self.assertIn("### two", r)

    def test_a_proven_tree_is_not_rechecked_and_a_clean_tree_after_a_pass_is_not_checked(self):
        self.cfg(checks=[{"cmd": ["true"]}]); self.dirty(); self.assertIsNone(done_gate.stop(self.payload))              # pass on this tree
        self.cfg(checks=[{"cmd": ["false"]}]); self.assertIsNone(done_gate.stop(self.payload))                           # same tree: remembered, check not run again
        sh(self.repo, "git", "commit", "-qam", "x"); self.assertIsNone(done_gate.stop(self.payload))                     # tree now clean: nothing to prove

    def test_no_progress_resets_when_only_the_failing_set_changes(self):
        self.cfg(checks=[{"name": "boom", "cmd": ["false"]}], max_blocks=10); self.dirty()
        done_gate.stop(self.payload); done_gate.stop(self.payload)                                                        # same failure twice on this tree
        self.cfg(checks=[{"name": "boom", "cmd": ["false"]}, {"name": "other", "cmd": ["false"]}], max_blocks=10)
        self.assertEqual(done_gate.stop(self.payload)["decision"], "block")                                              # different failing set: progress, same tree

    def test_lint_needs_a_lint_section_and_every_matching_rule_runs(self):
        open(f"{self.repo}/x.py", "w").write("x = 1\n"); ev = lambda: done_gate.edit({"cwd": self.repo, "tool_input": {"file_path": f"{self.repo}/x.py"}})
        self.cfg(checks=[{"cmd": ["true"]}]); self.assertIsNone(ev())                                                    # entry without lint
        self.cfg(lint=[{"glob": "*.py", "cmd": ["true"]}, {"glob": "x.*", "cmd": ["false"]}]); self.assertEqual(ev()["decision"], "block")   # second rule fails after first passes

    def write_cfg(self, doc): yaml.safe_dump(doc, open(f"{self.brain}/gates.yaml", "w"))

    def test_default_budget_is_three_blocks_and_entry_settings_beat_global_ones(self):
        self.write_cfg({"repos": {"proj": {"checks": [{"cmd": ["false"]}]}}})                # no max_blocks anywhere: built-in default
        out = []
        for i in range(4): self.dirty(f"v{i}"); out.append(done_gate.stop(self.payload))      # tree moves each time, so never "stuck"
        self.assertEqual([("decision" in o) for o in out], [True, True, True, False]); self.assertIn("after 3 blocks", out[3]["systemMessage"])
        self.write_cfg({"max_blocks": 10, "repos": {"proj": {"max_blocks": 1, "checks": [{"cmd": ["false"]}]}}})
        o = []
        for i in range(2): self.dirty(f"w{i}"); o.append(done_gate.stop(dict(self.payload, session_id="s5")))
        self.assertEqual([("decision" in x) for x in o], [True, False])                       # the entry's 1 wins over the global 10
        self.write_cfg({"timeout": 60, "repos": {"proj": {"timeout": 1, "checks": [{"cmd": ["sleep", "5"]}]}}}); self.dirty("t")
        self.assertIn("timed out after 1s", done_gate.stop(dict(self.payload, session_id="s6"))["reason"])
        self.write_cfg({"ignore": ["*.txt"], "repos": {"proj": {"checks": [{"cmd": ["false"]}]}}}); self.dirty("g")
        self.assertIsNone(done_gate.stop(dict(self.payload, session_id="s7")))                 # a global ignore applies to every repo

    def test_ignore_matches_basename_at_any_depth_and_path_globs(self):
        self.assertTrue(done_gate.ignored("a/b/run.log", ["*.log"])); self.assertTrue(done_gate.ignored("a/b/run.log", ["run.*"])); self.assertTrue(done_gate.ignored("scratch/n.txt", ["scratch/*"]))
        self.assertFalse(done_gate.ignored("src/n.txt", ["scratch/*", "*.log"])); self.assertFalse(done_gate.ignored("x", None))

    def test_rename_reports_only_the_new_path(self):
        sh(self.repo, "git", "mv", "a.txt", "b.txt")
        self.assertEqual(done_gate.changed_paths(self.repo), [("R ", "b.txt")])

    def test_lint_file_outside_the_repo_or_in_a_sibling_with_the_same_prefix_is_skipped(self):
        sib = self.repo + "2"; os.makedirs(sib); bad = f"{sib}/bad.py"; open(bad, "w").write("def (:\n")
        self.assertIsNone(done_gate.edit({"cwd": self.repo, "tool_input": {"file_path": bad}}))
        self.assertIsNone(done_gate.edit({"cwd": self.repo, "tool_input": {}}))              # no file_path

    def test_lint_resolves_symlinked_paths_to_the_real_repo(self):
        link = os.path.join(tempfile.mkdtemp(), "via-link"); os.symlink(self.repo, link); bad = f"{self.repo}/bad.py"; open(bad, "w").write("def (:\n")
        out = done_gate.edit({"cwd": self.repo, "tool_input": {"file_path": f"{link}/bad.py"}})               # the agent may name the file through a symlink
        self.assertEqual(out["decision"], "block"); self.assertIn("bad.py", out["reason"])

    def test_advisory_lint_names_the_post_tool_use_event(self):
        self.cfg(mode="advisory", lint=[{"glob": "*.py", "cmd": ["false"]}]); open(f"{self.repo}/x.py", "w").write("")
        out = done_gate.edit({"cwd": self.repo, "tool_input": {"file_path": f"{self.repo}/x.py"}})
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse"); self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith("done-gate (advisory): lint failed on x.py"))

    def test_session_id_cannot_escape_the_state_dir_and_missing_id_is_unknown(self):
        self.dirty(); self.cfg(checks=[{"cmd": ["true"]}])
        done_gate.stop(dict(self.payload, session_id="../../evil")); done_gate.stop({"cwd": self.repo})
        self.assertEqual(sorted(os.listdir(f"{self.brain}/state")), ["gate-evil.json", "gate-unknown.json"])
        self.assertFalse(os.path.exists(os.path.join(self.brain, "evil.json")))

    def test_corrupt_state_and_unparseable_or_non_mapping_config_degrade_to_a_normal_run(self):
        self.cfg(checks=[{"cmd": ["false"]}]); self.dirty()
        os.makedirs(f"{self.brain}/state"); open(f"{self.brain}/state/gate-s1.json", "w").write("{not json")
        self.assertEqual(done_gate.stop(self.payload)["decision"], "block")                    # corrupt state = no state
        open(f"{self.brain}/gates.yaml", "w").write("- just\n- a list\n"); self.assertIsNone(done_gate.stop(self.payload))
        open(f"{self.brain}/gates.yaml", "w").write("repos: [unclosed\n"); self.assertIsNone(done_gate.stop(self.payload))

    def test_config_and_state_lookup_order(self):
        home, other = tempfile.mkdtemp(), tempfile.mkdtemp(); self.cfg(checks=[{"cmd": ["false"]}]); self.dirty()
        for k in ("DONE_GATE_CONFIG", "DONE_GATE_STATE"): os.environ.pop(k)
        self.addCleanup(os.environ.__setitem__, "HOME", os.environ["HOME"]); os.environ["HOME"] = home; self.assertIsNone(done_gate.config_path())
        os.makedirs(f"{home}/.config/done-gate"); open(f"{home}/.config/done-gate/gates.yaml", "w").write("x: 1")
        self.assertEqual(done_gate.config_path(), f"{home}/.config/done-gate/gates.yaml")
        os.environ["BRAIN_DIR"] = self.brain; self.assertEqual(done_gate.config_path(), f"{self.brain}/gates.yaml")       # BRAIN_DIR beats ~/.config
        self.assertEqual(done_gate.state_dir(), f"{self.brain}/.cache")
        os.environ["DONE_GATE_CONFIG"] = f"{home}/.config/done-gate/gates.yaml"; self.assertEqual(done_gate.config_path(), f"{home}/.config/done-gate/gates.yaml")   # explicit beats BRAIN_DIR
        os.environ["DONE_GATE_STATE"] = other; self.assertEqual(done_gate.state_dir(), other)
        for k in ("BRAIN_DIR", "DONE_GATE_STATE"): os.environ.pop(k)
        self.assertEqual(done_gate.state_dir(), os.path.join(tempfile.gettempdir(), "done-gate"))

class Omp(unittest.TestCase):
    """omp-edit / omp-stop: omp sessions run from a directory that is not a repo, so the gate must follow the repos the session edited."""
    def setUp(self):
        self.brain = tempfile.mkdtemp(); self.work = os.path.realpath(tempfile.mkdtemp())          # work/ is NOT a git repo; work/a and work/b are
        for k, v in (("DONE_GATE_CONFIG", f"{self.brain}/gates.yaml"), ("DONE_GATE_STATE", f"{self.brain}/state")): os.environ[k] = v
        os.environ.pop("BRAIN_DIR", None)
        for n in "ab":
            d = os.path.join(self.work, n); os.makedirs(d)
            for c in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]): sh(d, "git", *c)
            open(f"{d}/f.txt", "w").write("1"); sh(d, "git", "add", "."); sh(d, "git", "commit", "-qm", "i")
        yaml.safe_dump({"max_blocks": 2, "repos": {n: {"checks": [{"name": f"check-{n}", "cmd": ["test", "-f", "ok.flag"]}], "lint": [{"glob": "*.py", "cmd": ["python3", "-m", "py_compile", "{file}"]}]} for n in "ab"}}, open(f"{self.brain}/gates.yaml", "w"))

    def touch(self, repo, text="2"): open(f"{self.work}/{repo}/f.txt", "w").write(text)
    def wrote(self, rel, pid=7, tool="write"): return done_gate.omp_edit({"session_id": "s", "cwd": self.work, "host_pid": pid, "tool_name": tool, "input": {"path": rel}})
    def stop(self, pid=7, **kw): return done_gate.omp_stop({"session_id": "s", "cwd": self.work, "host_pid": pid, **kw})

    def test_paths_come_from_path_paths_or_hashline_headers_and_resolve_against_the_cwd(self):
        P = lambda tool, **inp: done_gate.omp_paths({"tool_name": tool, "cwd": "/w", "input": inp})
        self.assertEqual(P("write", path="a/x.py"), ["/w/a/x.py"])
        self.assertEqual(P("write", path="/abs/x.py"), ["/abs/x.py"])
        self.assertEqual(P("edit", path="a/x.py", paths=["a/x.py", "b/y.py"], input="[a/x.py#AB12]\nPUT 1:\n+z\n"), ["/w/a/x.py", "/w/b/y.py"])
        self.assertEqual(P("edit", input="[a/x.py#AB12]\nPUT 1:\n+z\n[b/y.md#00FF]\nCUT 2\n+[not a header] x"), ["/w/a/x.py", "/w/b/y.md"])
        self.assertEqual(P("bash", path="a/x.py"), [])
        self.assertEqual(done_gate.omp_paths({"tool_name": "write", "input": "junk"}), [])

    def test_edit_lints_the_file_in_its_own_repo_and_records_that_repo(self):
        open(f"{self.work}/a/bad.py", "w").write("def (:\n"); open(f"{self.work}/b/ok.py", "w").write("x = 1\n")
        out = self.wrote("a/bad.py"); self.assertIn("lint failed on bad.py", out["additionalContext"]); self.assertIn("SyntaxError", out["additionalContext"])
        self.assertIsNone(self.wrote("b/ok.py"))
        self.assertEqual(sorted(done_gate.touched_roots({"host_pid": 7})), [f"{self.work}/a", f"{self.work}/b"])

    def test_edit_outside_any_repo_is_ignored_and_a_deleted_file_still_records_its_repo(self):
        loose = os.path.join(tempfile.mkdtemp(), "loose.py"); open(loose, "w").write("def (:\n")
        self.assertIsNone(self.wrote(loose)); self.assertEqual(done_gate.touched_roots({"host_pid": 7}), [])
        self.assertIsNone(self.wrote("a/gone/deleted.py")); self.assertEqual(done_gate.touched_roots({"host_pid": 7}), [f"{self.work}/a"])

    def test_stop_from_a_non_repo_cwd_gates_every_edited_repo(self):
        self.touch("a"); self.touch("b")
        self.assertIsNone(self.stop())                                                       # nothing recorded yet: the cwd is no repo, nothing to gate
        self.wrote("a/f.txt"); self.wrote("b/f.txt")
        out = self.stop(); self.assertEqual(out["decision"], "block"); self.assertIn("check-a", out["reason"]); self.assertIn("check-b", out["reason"])
        for n in "ab": open(f"{self.work}/{n}/ok.flag", "w").write("x")
        self.assertIsNone(self.stop())

    def test_edited_repos_are_per_omp_process(self):
        self.touch("a"); self.wrote("a/f.txt", pid=7)
        self.assertIsNone(self.stop(pid=8)); self.assertEqual(self.stop(pid=7)["decision"], "block")

    def test_dead_process_files_are_pruned_when_a_new_repo_is_recorded(self):
        os.makedirs(f"{self.brain}/state"); stale = f"{self.brain}/state/touched-9.txt"; open(stale, "w").write("x\n")
        os.utime(stale, (1, 1)); self.wrote("a/f.txt"); self.assertFalse(os.path.exists(stale))

    def test_block_budget_and_stand_down_are_counted_per_repo(self):
        self.touch("a"); self.wrote("a/f.txt")
        self.assertIn("(1/2)", self.stop()["reason"]); self.assertIn("(2/2)", self.stop()["reason"])
        out = self.stop(); self.assertTrue(out["continue"]); self.assertIn("NOT verified", out["additionalContext"]); self.assertNotIn("decision", out)
        self.touch("b"); self.wrote("b/f.txt")                                               # b has its own budget; a stays stood down (already announced for its tree)
        out = self.stop(); self.assertEqual(out["decision"], "block"); self.assertIn("(1/2)", out["reason"]); self.assertNotIn("NOT verified", out["reason"])   # a was announced already for its unchanged tree
        self.touch("a", "9"); self.touch("b", "9")                                           # a's tree changed and still fails: its new notice rides along with b's block
        out = self.stop(); self.assertEqual(out["decision"], "block"); self.assertIn("(2/2)", out["reason"]); self.assertIn("NOT verified", out["reason"])

    def test_a_stand_down_notice_costs_one_extra_turn_per_failing_tree_and_the_host_flag_does_not_matter(self):
        self.touch("a"); self.wrote("a/f.txt")
        yaml.safe_dump({"max_blocks": 0, "repos": {"a": {"checks": [{"name": "check-a", "cmd": ["false"]}]}}}, open(f"{self.brain}/gates.yaml", "w"))
        self.assertTrue(self.stop()["continue"])                                             # announced
        self.assertIsNone(self.stop()); self.assertIsNone(self.stop())                       # re-stops stay silent although the notice text changes (limit, then no-progress)
        self.touch("a", "3"); self.assertTrue(self.stop()["continue"])                       # the tree changed and still fails: announced again
        self.touch("a", "4"); self.assertTrue(self.stop(stop_hook_active=True)["continue"])  # hosts set the flag after a block too; it must not hide the notice

    def test_advisory_notice_is_also_announced_once(self):
        self.touch("a"); self.wrote("a/f.txt")
        yaml.safe_dump({"repos": {"a": {"mode": "advisory", "checks": [{"name": "check-a", "cmd": ["false"]}]}}}, open(f"{self.brain}/gates.yaml", "w"))
        out = self.stop(); self.assertIn("advisory", out["additionalContext"]); self.assertIsNone(self.stop())

    def test_cli_modes_speak_json_on_stdin_and_stdout(self):
        self.touch("a"); open(f"{self.work}/a/bad.py", "w").write("def (:\n")
        run = lambda mode, p: subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "done_gate.py"), mode], input=json.dumps(p), capture_output=True, text=True)
        r = run("omp-edit", {"session_id": "s", "cwd": self.work, "host_pid": 7, "tool_name": "write", "input": {"path": "a/bad.py"}})
        self.assertEqual(r.returncode, 0); self.assertIn("lint failed on bad.py", json.loads(r.stdout)["additionalContext"])
        r = run("omp-stop", {"session_id": "s", "cwd": self.work, "host_pid": 7}); self.assertEqual(r.returncode, 0); self.assertEqual(json.loads(r.stdout)["decision"], "block")

class BoundedStop(unittest.TestCase):
    """omp-stop with `wait_s`. omp drops a stop handler's answer after 30s, so a slow gate must answer in time and finish in a detached worker; every call here is a
    separate CLI process, as in production. The check waits for a `go` file (outside the repo, so creating it does not change the tree) and logs each start."""
    def setUp(self):
        self.brain = tempfile.mkdtemp(); self.work = os.path.realpath(tempfile.mkdtemp()); self.state = f"{self.brain}/state"
        self.go, self.log = f"{self.brain}/go", f"{self.brain}/starts"
        for k, v in (("DONE_GATE_CONFIG", f"{self.brain}/gates.yaml"), ("DONE_GATE_STATE", self.state)): os.environ[k] = v
        os.environ.pop("BRAIN_DIR", None); self.env = dict(os.environ)
        self.repo = os.path.join(self.work, "a"); os.makedirs(self.repo)
        for c in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]): sh(self.repo, "git", *c)
        open(f"{self.repo}/f.txt", "w").write("1"); sh(self.repo, "git", "add", "."); sh(self.repo, "git", "commit", "-qm", "i")
        self.addCleanup(self.reap); self.cfg()

    def cfg(self, mode="enforce", cmd=None):
        slow = f"echo x >> {shlex.quote(self.log)}; while [ ! -f {shlex.quote(self.go)} ]; do sleep 0.05; done; test -f ok.flag"
        yaml.safe_dump({"max_blocks": 2, "repos": {"a": {"mode": mode, "checks": [{"name": "slow", "cmd": cmd or ["sh", "-c", slow]}]}}}, open(f"{self.brain}/gates.yaml", "w"))

    def dirty(self, text="2"): open(f"{self.repo}/f.txt", "w").write(text)
    def release(self): open(self.go, "w").close()
    def starts(self): return open(self.log).read().count("x") if os.path.exists(self.log) else 0
    def runs(self): return sorted(glob.glob(f"{self.state}/run-*.json"))

    def stop(self, wait=0.3, session="s"):
        payload = {"session_id": session, "cwd": self.repo, "host_pid": 7, **({"wait_s": wait} if wait else {})}
        t = time.monotonic()
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "done_gate.py"), "omp-stop"], input=json.dumps(payload), capture_output=True, text=True, env=self.env, timeout=30)
        self.took = time.monotonic() - t; self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def worker_pid(self):
        for _ in range(100):
            for f in self.runs():
                pid = (done_gate.read_run(f) or {}).get("pid")
                if isinstance(pid, int): return pid
            time.sleep(0.05)
        self.fail("no worker announced itself")

    def gone(self, pid):
        for _ in range(100):
            try: os.kill(pid, 0)
            except ProcessLookupError: return True
            time.sleep(0.05)
        return False

    def reap(self):
        for f in self.runs():
            pid = (done_gate.read_run(f) or {}).get("pid")
            if isinstance(pid, int):
                try: os.killpg(pid, signal.SIGKILL)
                except OSError: pass

    def test_a_slow_gate_answers_in_time_as_still_running_and_the_next_stop_collects_the_result(self):
        self.dirty()
        out = self.stop(); self.assertEqual(out["decision"], "block"); self.assertIn("still running", out["reason"]); self.assertNotIn("(1/", out["reason"])
        self.assertLess(self.took, 10)                                                       # the check cannot finish before `go`: the call must not wait for it
        self.assertEqual(glob.glob(f"{self.state}/gate-*.json"), [])                         # waiting spent no block budget
        self.release()                                                                       # ok.flag is missing, so the check now fails
        out = self.stop(wait=20); self.assertEqual(out["decision"], "block"); self.assertIn("checks failed (1/2)", out["reason"]); self.assertIn("slow", out["reason"])
        self.assertEqual(self.starts(), 1)                                                   # the second stop attached to the first worker, it did not rerun the checks
        self.assertEqual(self.runs(), [])
        out = self.stop(wait=20); self.assertIn("checks failed (2/2)", out["reason"]); self.assertEqual(self.starts(), 2)   # an answer is used once: a re-stop judges afresh and spends its own block

    def test_a_passing_answer_is_collected_silently(self):
        self.dirty(); self.release(); open(f"{self.repo}/ok.flag", "w").close()
        self.assertIsNone(self.stop(wait=20)); self.assertEqual(self.runs(), [])

    def test_a_tree_that_changed_while_the_checks_ran_never_gets_the_old_answer(self):
        self.dirty("2"); self.stop(); old = self.worker_pid()
        self.dirty("3"); out = self.stop()
        self.assertIn("still running", out["reason"]); self.assertTrue(self.gone(old))       # a new tree starts a new run and the old worker is killed
        self.assertEqual(len(self.runs()), 1)
        self.release(); out = self.stop(wait=20); self.assertIn("checks failed (1/2)", out["reason"])
        self.assertEqual([json.load(open(f)).get("blocks") for f in glob.glob(f"{self.state}/gate-*.json")], [1])   # only the answer for the current tree spent budget

    def test_a_worker_killed_before_it_answered_is_restarted_not_waited_on_forever(self):
        self.dirty(); self.stop(); pid = self.worker_pid()
        os.killpg(pid, signal.SIGKILL); self.assertTrue(self.gone(pid))
        self.release(); out = self.stop(wait=20); self.assertIn("checks failed (1/2)", out["reason"])

    def test_a_worker_that_keeps_dying_ends_in_not_verified_not_in_endless_restarts(self):
        self.dirty(); stop = threading.Event()
        def killer():
            while not stop.is_set():
                for f in self.runs():
                    pid = (done_gate.read_run(f) or {}).get("pid")
                    if isinstance(pid, int):
                        try: os.killpg(pid, signal.SIGKILL)
                        except OSError: pass
                time.sleep(0.02)
        t = threading.Thread(target=killer); t.start()
        try: out = self.stop(wait=20)
        finally: stop.set(); t.join()
        self.assertTrue(out["continue"]); self.assertIn("NOT verified", out["additionalContext"]); self.assertNotIn("decision", out); self.assertLess(self.took, 15)

    def test_a_crash_in_the_worker_is_reported_as_not_verified_never_as_a_pass(self):
        self.cfg(cmd=5); self.dirty()                                                        # a check whose argv is not a list: run() raises TypeError
        out = self.stop(wait=20); self.assertTrue(out["continue"]); self.assertIn("crashed", out["additionalContext"]); self.assertIn("NOT verified", out["additionalContext"])

    def test_advisory_gates_never_block_even_while_slow(self):
        self.cfg(mode="advisory"); self.dirty()
        self.assertIsNone(self.stop())
        self.release(); out = self.stop(wait=20); self.assertIn("advisory", out["additionalContext"])   # the finished notice arrives with the next stop

    def test_nothing_to_judge_starts_no_worker_and_without_wait_s_the_gate_runs_to_the_end(self):
        self.assertIsNone(self.stop(wait=20)); self.assertEqual(self.runs(), [])             # clean tree
        self.dirty(); self.release()
        out = self.stop(wait=None); self.assertIn("checks failed (1/2)", out["reason"]); self.assertEqual(self.runs(), [])   # no wait_s: the gate runs to the end inside the call

    def test_a_new_run_prunes_old_run_files_but_keeps_other_sessions_recent_ones(self):
        os.makedirs(self.state); stale, other = (f"{self.state}/run-{c * 12}-{'0' * 16}.json" for c in "01")
        for f in (stale, other): open(f, "w").write("{}")
        os.utime(stale, (1, 1))
        self.dirty(); self.stop()
        self.assertFalse(os.path.exists(stale)); self.assertTrue(os.path.exists(other))

    def test_sessions_judge_the_same_tree_separately(self):
        self.dirty(); self.stop(session="s"); self.stop(session="t")
        self.assertEqual(len(self.runs()), 2)                                                # one run file and worker per session; neither kills nor attaches to the other

    def planted(self, run):
        key, _ = done_gate.tree_key({"session_id": "s", "cwd": self.repo}); os.makedirs(self.state); done_gate.write_run(done_gate.run_path({"session_id": "s"}, key), run)

    def test_a_claimed_run_whose_worker_never_announced_is_restarted_once_the_start_window_has_passed(self):
        self.dirty(); self.release(); self.planted({"pid": None, "started": time.time() - 60})
        out = self.stop(wait=20); self.assertIn("checks failed (1/2)", out["reason"]); self.assertEqual(self.starts(), 1)

    def test_a_run_older_than_an_hour_is_not_trusted_even_if_its_pid_is_alive(self):
        self.dirty(); self.release(); self.planted({"pid": os.getpid(), "started": time.time() - 7200})      # the pid may have been reused by an unrelated process
        out = self.stop(wait=20); self.assertIn("checks failed (1/2)", out["reason"]); self.assertEqual(self.starts(), 1)

class ExtensionInstall(unittest.TestCase):
    def test_installs_a_wrapper_per_harness_with_the_baked_paths_and_removes_only_that_file(self):
        import install
        for harness, module, types in (("omp", "omp_extension.ts", "@oh-my-pi/pi-coding-agent"), ("pi", "pi_extension.ts", "@earendil-works/pi-coding-agent")):
            d = os.path.join(tempfile.mkdtemp(), "extensions"); other = os.path.join(d, "mine.ts")
            path = install.apply_extension(harness, d, config="rel/gates.yaml", state="/s"); open(other, "w").write("// mine\n")
            src = open(path).read()
            self.assertEqual(path, os.path.join(d, "done-gate.ts"))
            self.assertIn(json.dumps(os.path.join(ROOT, "scripts", module)), src); self.assertIn(f'from "{types}"', src)         # the harness's own adapter and type package
            self.assertIn(json.dumps({"script": os.path.join(ROOT, "scripts", "done_gate.py"), "config": os.path.abspath("rel/gates.yaml"), "state": "/s"}), src)
            install.apply_extension(harness, d, config="rel/gates.yaml", state="/s"); self.assertEqual(open(path).read(), src)  # re-running rewrites the same file
            install.apply_extension(harness, d, uninstall=True); self.assertFalse(os.path.exists(path)); self.assertTrue(os.path.exists(other))
            install.apply_extension(harness, d, uninstall=True)                                                                 # removing twice is fine

    def test_cli_installs_into_the_given_dir_and_rejects_an_unknown_harness(self):
        d = os.path.join(tempfile.mkdtemp(), "ext"); script = os.path.join(ROOT, "scripts", "install.py")
        r = subprocess.run([sys.executable, script, "--harness", "pi", "--extensions-dir", d], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0); self.assertTrue(os.path.exists(f"{d}/done-gate.ts")); self.assertIn("restart pi", r.stdout)
        r = subprocess.run([sys.executable, script, "--harness", "emacs", "--extensions-dir", d], capture_output=True, text=True); self.assertNotEqual(r.returncode, 0)

class Cli(unittest.TestCase):
    """The hook entry point: JSON on stdin, JSON on stdout, exit 0 (2 only for an unknown mode)."""
    def setUp(self):
        self.brain = tempfile.mkdtemp(); self.repo = os.path.join(tempfile.mkdtemp(), "proj"); os.makedirs(self.repo)
        for c in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]): sh(self.repo, "git", *c)
        open(f"{self.repo}/a.py", "w").write("1\n"); sh(self.repo, "git", "add", "."); sh(self.repo, "git", "commit", "-qm", "i")
        yaml.safe_dump({"repos": {"proj": {"checks": [{"name": "boom", "cmd": ["false"]}], "lint": [{"glob": "*.py", "cmd": ["false"]}]}}}, open(f"{self.brain}/gates.yaml", "w"))
        self.env = {**os.environ, "DONE_GATE_CONFIG": f"{self.brain}/gates.yaml", "DONE_GATE_STATE": f"{self.brain}/state"}

    def run_cli(self, mode, payload, raw=None):
        return subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "done_gate.py"), mode], input=raw if raw is not None else json.dumps(payload), capture_output=True, text=True, env=self.env)

    def test_stop_and_edit_modes_emit_json_and_exit_zero(self):
        open(f"{self.repo}/a.py", "w").write("2\n")
        r = self.run_cli("stop", {"session_id": "c", "cwd": self.repo}); self.assertEqual(r.returncode, 0); self.assertEqual(json.loads(r.stdout)["decision"], "block"); self.assertIn("boom", r.stdout)
        r = self.run_cli("edit", {"cwd": self.repo, "tool_input": {"file_path": f"{self.repo}/a.py"}}); self.assertEqual(r.returncode, 0); self.assertIn("lint failed on a.py", json.loads(r.stdout)["reason"])

    def test_cwd_defaults_to_the_process_directory(self):
        open(f"{self.repo}/a.py", "w").write("3\n")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "done_gate.py"), "stop"], input="{}", capture_output=True, text=True, env=self.env, cwd=self.repo)
        self.assertEqual(json.loads(r.stdout)["decision"], "block")

    def test_silent_when_nothing_to_say_and_tolerant_of_bad_input(self):
        r = self.run_cli("stop", {"session_id": "c", "cwd": self.repo}); self.assertEqual((r.returncode, r.stdout), (0, ""))   # clean tree
        r = self.run_cli("stop", None, raw="not json"); self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = self.run_cli("bogus", {}); self.assertEqual(r.returncode, 2); self.assertIn("Evidence gates", r.stdout)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "done_gate.py")], input="{}", capture_output=True, text=True, env=self.env); self.assertEqual(r.returncode, 2)

if __name__ == "__main__":
    unittest.main()
