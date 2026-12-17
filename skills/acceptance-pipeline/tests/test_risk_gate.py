#!/usr/bin/env python3
import json, os, subprocess, sys, tempfile, unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "risk_gate.py")
CFG = {"scenarios": ["features/**"], "high_risk": ["src/auth/**", "**/migrations/**"]}


def run(files, *extra, cfg=CFG):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, ".acceptance.json")
        if cfg is not None:
            with open(p, "w") as fh: json.dump(cfg, fh)
        r = subprocess.run([sys.executable, SCRIPT, "--config", p, *extra, "--files", *files],
                           capture_output=True, text=True)
        return r.returncode, r.stdout


class RiskGate(unittest.TestCase):
    def test_plain_code_is_low(self):
        self.assertEqual(run(["src/cart/add.py"])[0], 0)

    def test_scenario_change_is_high_and_fails_unapproved(self):
        rc, out = run(["src/cart/add.py", "features/cart/add.feature"])
        self.assertEqual(rc, 1); self.assertIn("tier=high", out)

    def test_high_risk_path_nested_migration(self):
        self.assertEqual(run(["services/x/migrations/001.sql"])[0], 1)

    def test_approved_high_passes(self):
        self.assertEqual(run(["src/auth/login.py"], "--approved")[0], 0)

    def test_prefix_lookalike_not_matched(self):
        self.assertEqual(run(["src/authors/a.py"])[0], 0)

    def test_missing_config_is_usage_error(self):
        self.assertEqual(run(["a"], cfg=None)[0], 2)

    def test_stdin_keeps_spaces_in_a_protected_path(self):
        with tempfile.TemporaryDirectory() as d:
            config = os.path.join(d, ".acceptance.json")
            with open(config, "w") as fh:
                json.dump({"scenarios": ["acceptance tests/**"]}, fh)
            result = subprocess.run([sys.executable, SCRIPT, "--config", config],
                                    input="acceptance tests/cart.feature\n", text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("HIGH acceptance tests/cart.feature", result.stdout)

    def test_rename_of_a_high_risk_file_is_still_high(self):
        with tempfile.TemporaryDirectory() as d:
            g = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True)
            os.makedirs(os.path.join(d, "src", "auth"))
            with open(os.path.join(d, "src", "auth", "login.py"), "w") as fh: fh.write("a\nb\nc\nd\n")
            with open(os.path.join(d, ".acceptance.json"), "w") as fh: json.dump(CFG, fh)
            g("init", "-q"); g("add", "."); g("commit", "-qm", "1")
            g("mv", "src/auth/login.py", "login.py")  # the destination matches nothing; the source is high risk
            r = subprocess.run([sys.executable, SCRIPT, "--base", "HEAD"], capture_output=True, text=True, cwd=d)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr); self.assertIn("src/auth/login.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
