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


if __name__ == "__main__":
    unittest.main()
