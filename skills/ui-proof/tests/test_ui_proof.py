#!/usr/bin/env python3
"""proof.py check/shot/rec against a fake `xcrun` (no simulator needed)."""
import os, stat, subprocess, sys, tempfile, unittest

PROOF = os.path.join(os.path.dirname(__file__), "..", "scripts", "proof.py")
FAKE = '''#!/usr/bin/env python3
import sys, time, signal
a = sys.argv[1:]
if a[:2] == ["simctl", "list"]:
    print("== Devices ==\\n    iPhone Test (AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE) (Shutdown)")
elif a[:2] == ["simctl", "io"] and a[3] == "screenshot":
    open(__import__("os").environ["FAKE_LOG"], "a").write(a[2] + "\\n")
    open(a[4], "wb").write(open(__import__("os").environ["FAKE_PNG"], "rb").read())
elif a[:2] == ["simctl", "io"] and a[3] == "recordVideo":
    out = a[-1]
    box = []
    time.sleep(float(__import__("os").environ.get("FAKE_REC_DELAY", "0")))  # a recorder that is slow to create its file
    signal.signal(signal.SIGINT, lambda *_: (box[0].write(b"mov"), box[0].close(), sys.exit(0)))
    box.append(open(out, "wb"))
    time.sleep(30)
'''


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "bin"))
        x = os.path.join(self.d, "bin", "xcrun"); open(x, "w").write(FAKE); os.chmod(x, 0o755)
        self.env = dict(os.environ, PATH=os.path.join(self.d, "bin") + os.pathsep + os.environ["PATH"],
                        PROOF_DIR=os.path.join(self.d, "p"), FAKE_PNG=os.path.join(self.d, "img"),
                        FAKE_LOG=os.path.join(self.d, "devices.log"))
        self.env.pop("PROOF_DEVICE", None)

    def run_p(self, *a, png=b"A"):
        open(self.env["FAKE_PNG"], "wb").write(png)
        return subprocess.run([sys.executable, PROOF, *a], env=self.env, capture_output=True, text=True)

    def test_complete_when_after_differs(self):
        self.assertEqual(self.run_p("shot", "before", "home", png=b"A").returncode, 0)
        self.assertEqual(self.run_p("shot", "after", "home", png=b"B").returncode, 0)
        r = self.run_p("check"); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("COMPLETE", open(os.path.join(self.env["PROOF_DIR"], "EVIDENCE.md")).read())

    def test_identical_after_fails(self):
        self.run_p("shot", "before", "home", png=b"A"); self.run_p("shot", "after", "home", png=b"A")
        r = self.run_p("check"); self.assertNotEqual(r.returncode, 0); self.assertIn("byte-identical", r.stderr)

    def test_missing_before_fails_unless_after_only(self):
        self.run_p("shot", "after", "home", png=b"B")
        self.assertNotEqual(self.run_p("check").returncode, 0)
        self.assertEqual(self.run_p("check", "--after-only").returncode, 0)

    def test_empty_capture_fails(self):
        self.run_p("shot", "before", "home", png=b""); self.run_p("shot", "after", "home", png=b"B")
        r = self.run_p("check"); self.assertNotEqual(r.returncode, 0); self.assertIn("empty", r.stderr)

    def test_after_older_than_before_is_a_stale_capture(self):
        # A rerun recaptured before, but the new after failed or was skipped: the old after must not pass.
        self.run_p("shot", "after", "home", png=b"OLD-AFTER")
        self.run_p("shot", "before", "home", png=b"NEW-BEFORE")
        d = self.env["PROOF_DIR"]  # set the order explicitly: do not depend on filesystem timestamp granularity
        os.utime(os.path.join(d, "after-home.png"), ns=(1_000_000_000, 1_000_000_000))
        os.utime(os.path.join(d, "before-home.png"), ns=(2_000_000_000, 2_000_000_000))
        r = self.run_p("check"); self.assertNotEqual(r.returncode, 0); self.assertIn("older than before", r.stderr)

    def test_rec_start_waits_for_the_new_file_not_a_leftover_from_an_earlier_run(self):
        os.makedirs(self.env["PROOF_DIR"], exist_ok=True)
        old = os.path.join(self.env["PROOF_DIR"], "before-flow.mov")
        open(old, "wb").write(b"OLD")
        self.env["FAKE_REC_DELAY"] = "0.5"
        r = self.run_p("rec", "before", "flow", "start"); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(open(old, "rb").read(), b"OLD")  # returned only after the recorder created its own file
        self.assertEqual(self.run_p("rec", "before", "flow", "stop").returncode, 0)
        self.assertEqual(open(old, "rb").read(), b"mov")

    def devices_used(self):
        return open(self.env["FAKE_LOG"]).read().split()

    def test_boot_name_is_remembered_by_later_shots(self):
        udid = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"
        r = self.run_p("boot", "iPhone Test"); self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(r.stdout.strip(), udid)
        self.run_p("shot", "before", "home")
        self.assertEqual(self.devices_used(), [udid])  # not "booted"

    def test_proof_device_env_overrides_the_remembered_device(self):
        self.run_p("boot", "iPhone Test")
        self.env["PROOF_DEVICE"] = "OTHER"
        self.run_p("shot", "before", "home")
        self.assertEqual(self.devices_used(), ["OTHER"])

    def test_shot_without_boot_targets_booted(self):
        self.run_p("shot", "before", "home")
        self.assertEqual(self.devices_used(), ["booted"])

    def test_stop_after_the_recorder_died_fails_cleanly_and_clears_the_pidfile(self):
        self.run_p("rec", "before", "flow", "start")
        pidf = os.path.join(self.env["PROOF_DIR"], "before-flow.mov.pid")
        os.kill(int(open(pidf).read()), 9)
        import time; time.sleep(0.3)
        r = self.run_p("rec", "before", "flow", "stop")
        self.assertNotEqual(r.returncode, 0); self.assertNotIn("Traceback", r.stderr); self.assertIn("no longer running", r.stderr)
        self.assertFalse(os.path.exists(pidf))

    def test_stop_never_signals_an_unrelated_process_with_a_reused_pid(self):
        bystander = subprocess.Popen(["sleep", "30"])
        try:
            os.makedirs(self.env["PROOF_DIR"], exist_ok=True)
            open(os.path.join(self.env["PROOF_DIR"], "before-flow.mov.pid"), "w").write(str(bystander.pid))
            r = self.run_p("rec", "before", "flow", "stop")
            self.assertNotEqual(r.returncode, 0)
            self.assertIsNone(bystander.poll(), "the bystander was signalled")
        finally:
            bystander.kill(); bystander.wait()

    def test_no_evidence_fails(self):
        self.assertNotEqual(self.run_p("check").returncode, 0)

    def test_bad_name_rejected(self):
        self.assertNotEqual(self.run_p("shot", "before", "../x").returncode, 0)
        self.assertNotEqual(self.run_p("shot", "during", "x").returncode, 0)

    def test_recording_start_stop_and_running_blocks_check(self):
        self.assertEqual(self.run_p("rec", "before", "flow", "start").returncode, 0)
        r = self.run_p("check"); self.assertIn("still running", r.stderr)
        self.assertEqual(self.run_p("rec", "before", "flow", "stop").returncode, 0)
        self.assertEqual(open(os.path.join(self.env["PROOF_DIR"], "before-flow.mov"), "rb").read(), b"mov")
        self.run_p("rec", "after", "flow", "start"); self.run_p("rec", "after", "flow", "stop")
        # both videos exist now, after == before bytes -> identical failure, not a running failure
        r = self.run_p("check")
        self.assertNotEqual(r.returncode, 0); self.assertIn("byte-identical", r.stderr); self.assertNotIn("still running", r.stderr)


if __name__ == "__main__":
    unittest.main()
