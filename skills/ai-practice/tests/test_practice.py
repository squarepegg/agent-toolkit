#!/usr/bin/env python3
"""Tests for practice.py (stdlib, no model). python3 skills/ai-practice/tests/test_practice.py"""
import contextlib, copy, importlib.util, io, json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__)); SK = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location("practice", os.path.join(SK, "scripts", "practice.py"))
pr = importlib.util.module_from_spec(spec); spec.loader.exec_module(pr)
RUBRIC = os.path.join(SK, "rubric.json")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = pr.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def spit(p, t):
    with open(p, "w") as f:
        f.write(t)


def item(**kw):
    base = {"id": "x", "practice": "p", "metric": "m", "better": "up", "floor": 0.1, "proxy": False, "tier": "C", "verified": True,
            "source": "https://example.com/s", "caveat": "c", "experiment": "do x"}
    base.update(kw); return base


def weeks(metric, values):
    return [{"week": "W%02d" % i, "metrics": {metric: v}} for i, v in enumerate(values)]


class Rubric(unittest.TestCase):
    def test_shipped_rubric_is_clean_and_sourced(self):
        items = pr.load_rubric(RUBRIC)
        self.assertEqual(pr.rubric_problems(items), [])
        self.assertTrue(all(i["source"].startswith("https://") for i in items))
        for i in items:                                         # a claim marked verified must say what it did not verify when it is weak
            if i["tier"] in ("C", "D") or not i["verified"]:
                self.assertTrue(i["caveat"].strip())
        self.assertEqual(run("rubric")[0], 0)

    def test_problems_table(self):
        cases = {
            "no source": item(source=""), "http source": item(source="http://example.com"), "bad tier": item(tier="E"),
            "verified not bool": item(verified="yes"), "no caveat": item(caveat=" "), "no experiment": item(experiment=""),
            "bad better": item(better="sideways"), "flagged metric without floor": item(floor=0),
        }
        for name, it in cases.items():
            self.assertTrue(pr.rubric_problems([it]), name)
        self.assertTrue(pr.rubric_problems([item(), item()]))                          # duplicate id
        self.assertEqual(pr.rubric_problems([item(metric=None, better="none", floor=0)]), [])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as t:
            bad = os.path.join(t, "r.json"); spit(bad, json.dumps({"items": [item(source="")]}))
            self.assertEqual(run("rubric", "--file", bad)[0], 1)
            self.assertEqual(run("rubric", "--file", os.path.join(t, "none.json"))[0], 2)


class Review(unittest.TestCase):
    def labels(self, items, ws):
        rows, exp = pr.review(items, ws); return {r[0]: r[3] for r in rows}, exp

    def test_status_table(self):
        base = [0.5] * 6
        up = lambda vals: self.labels([item(id="a")], weeks("m", vals))
        self.assertEqual(up(base + [0.5])[0]["a"], "HOLD")
        self.assertEqual(up(base + [0.41])[0]["a"], "HOLD")           # 0.09 below the median: under the 0.1 floor
        self.assertEqual(up(base + [0.4])[0]["a"], "WATCH")           # exactly the floor counts
        self.assertEqual(up(base + [0.3, 0.3])[0]["a"], "DRIFT")      # two weeks in a row
        self.assertEqual(up(base + [0.9])[0]["a"], "HOLD")            # better than baseline is never flagged
        self.assertEqual(up([0.5] * 3 + [0.1])[0]["a"], "no baseline")
        self.assertEqual(up(base + [None])[0]["a"], "no data")
        down = self.labels([item(id="d", better="down", floor=1.0)], weeks("m", [1.0] * 6 + [2.0]))[0]["d"]
        self.assertEqual(down, "WATCH")                               # direction matters
        self.assertEqual(self.labels([item(id="n", better="none")], weeks("m", base + [0.0]))[0]["n"], "info")

    def test_report_only_metric_shows_from_the_first_week(self):
        it = item(id="n", better="none", floor=0)
        self.assertEqual(self.labels([it], weeks("m", [0.3]))[0]["n"], "info")      # no baseline needed
        self.assertEqual(self.labels([item(id="n", better="none", floor=None)], weeks("m", [0.3, 0.4]))[0]["n"], "info")
        self.assertEqual(self.labels([it], weeks("m", [0.3, None]))[0]["n"], "no data")

    def test_nothing_flagged_still_ends_with_one_experiment(self):
        ws = weeks("m", [0.5] * 7)
        measured = item(id="measured", metric="m", tier="A", experiment="EM")
        unmeasured = item(id="by-hand", metric=None, better="none", floor=0, tier="B", experiment="EH")
        rows, exp = pr.review([measured, unmeasured], ws)
        self.assertEqual(exp["experiment"], "EH")                        # a practice you cannot measure yet comes first
        _, exp = pr.review([measured], ws); self.assertEqual(exp["experiment"], "EM")   # else the best verified tier
        _, exp = pr.review([item(tier="D"), item(id="y", verified=False)], ws); self.assertIsNone(exp)
        with tempfile.TemporaryDirectory() as t:
            c, r = os.path.join(t, "c.json"), os.path.join(t, "r.json")
            spit(c, json.dumps({"weeks": ws})); spit(r, json.dumps({"items": [measured, unmeasured]}))
            code, out, _ = run("review", c, "--file", r)
            self.assertEqual(code, 0); self.assertIn("Experiment for next week (by-hand", out); self.assertIn("nothing flagged", out)

    def test_item_without_an_id_is_a_problem_not_a_crash(self):
        noid = item(); noid.pop("id")
        self.assertTrue(any("id missing" in p for p in pr.rubric_problems([noid])))
        self.assertTrue(any("must be an object" in p for p in pr.rubric_problems(["x"])))
        with tempfile.TemporaryDirectory() as t:
            r, c = os.path.join(t, "r.json"), os.path.join(t, "c.json")
            spit(r, json.dumps({"items": [dict(noid, verified=False), "x"]})); spit(c, json.dumps({"weeks": weeks("m", [0.5] * 6)}))
            code, out, err = run("rubric", "--file", r); self.assertEqual(code, 1); self.assertIn("id missing", out)
            self.assertEqual(run("review", c, "--file", r)[0], 2)

    def test_review_refuses_an_invalid_rubric(self):
        with tempfile.TemporaryDirectory() as t:
            f, r = os.path.join(t, "c.json"), os.path.join(t, "r.json")
            spit(f, json.dumps({"weeks": weeks("m", [0.6] * 6 + [0.1])}))
            spit(r, json.dumps({"items": [item(verified=True, source="")]}))          # claims verified, has no source
            code, out, err = run("review", f, "--file", r)
            self.assertEqual(code, 2); self.assertIn("problems", err); self.assertNotIn("Experiment", out)
            spit(r, json.dumps({"items": [item(tier="E")]}))                            # would crash TIERS.index
            self.assertEqual(run("review", f, "--file", r)[0], 2)

    def test_baseline_is_a_median_of_earlier_weeks_only(self):
        ws = weeks("m", [0.5, 0.5, 0.5, 0.5, 0.0, 0.5, 0.5])         # one outlier week does not move the median
        self.assertEqual(self.labels([item(id="a")], ws)[0]["a"], "HOLD")
        ws = weeks("m", [0.9] * 9 + [0.5] * 8 + [0.5])                # only the 8 weeks before it are used: 0.5 is normal for you now
        self.assertEqual(self.labels([item(id="a")], ws)[0]["a"], "HOLD")
        ws = weeks("m", [0.9] * 8 + [0.5] * 1)
        self.assertEqual(self.labels([item(id="a")], ws)[0]["a"], "WATCH")

    def test_experiment_choice(self):
        ws = [{"week": "W%d" % i, "metrics": {"a": 0.5, "b": 0.5, "c": 0.5, "d": 0.5}} for i in range(6)]
        ws.append({"week": "W6", "metrics": {"a": 0.0, "b": 0.0, "c": 0.0, "d": 0.0}})
        items = [item(id="a", metric="a", tier="C", experiment="EA"), item(id="b", metric="b", tier="A", experiment="EB"),
                 item(id="c", metric="c", tier="D", experiment="EC"), item(id="d", metric="d", tier="A", verified=False, experiment="ED")]
        _, exp = pr.review(items, ws)
        self.assertEqual(exp["experiment"], "EB")                     # best tier first; tier D and unverified leads never pick it
        _, exp = pr.review([items[2], items[3]], ws); self.assertIsNone(exp)
        ws[-2]["metrics"]["a"] = 0.0                                  # DRIFT outranks a better-tier WATCH
        _, exp = pr.review([items[0], items[1]], ws[:-1] + [ws[-1]]); self.assertEqual(exp["experiment"], "EA")

    def test_cli_output(self):
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "c.json"); spit(f, json.dumps({"weeks": weeks("verify_rate", [0.6] * 6 + [0.2])}))
            code, out, _ = run("review", f)
            self.assertEqual(code, 0); self.assertIn("WATCH", out); self.assertIn("Experiment for next week (verify-before-done", out)
            self.assertIn("caveat:", out)
            spit(f, "{nope"); self.assertEqual(run("review", f)[0], 2)


class Calibrate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); os.environ["AI_PRACTICE_HOME"] = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup(); os.environ.pop("AI_PRACTICE_HOME", None)

    def test_flow_and_report(self):
        for lbl, ai, est, conf in (("a", "yes", 30, 0.9), ("b", "no", 60, 0.9), ("c", "yes", 20, 0.5)):
            self.assertEqual(run("calibrate", "log", lbl, "--est", str(est), "--conf", str(conf), "--ai", ai)[0], 0)
        self.assertEqual(run("calibrate", "close", "T1", "--actual", "60", "--good", "no")[0], 0)
        self.assertEqual(run("calibrate", "close", "T2", "--actual", "60", "--good", "yes")[0], 0)
        run("calibrate", "refuse", "big refactor")
        r = pr.calibration(pr.events())
        self.assertEqual((r["n"], r["open"], r["refused"]), (2, 1, 1))
        self.assertAlmostEqual(r["brier"], (0.81 + 0.01) / 2)
        self.assertAlmostEqual(r["overconfidence"], 0.9 - 0.5)
        self.assertEqual(r["est_ratio"], statistics_median([2.0, 1.0]))
        self.assertEqual((r["ai"]["n"], r["noai"]["n"]), (1, 1))
        self.assertEqual((r["ai"]["good"], r["noai"]["good"]), (0.0, 1.0))
        code, out, _ = run("calibrate", "report")
        self.assertIn("noise", out); self.assertIn("declined 1", out)

    def test_refusals(self):
        self.assertEqual(run("calibrate", "log", "a", "--est", "10", "--conf", "1.5", "--ai", "yes")[0], 2)    # confidence out of range
        self.assertEqual(run("calibrate", "log", "a", "--est", "10", "--conf", "0.5")[0], 2)                   # neither --ai nor --flip
        self.assertEqual(run("calibrate", "log", "a", "--est", "10", "--conf", "0.5", "--ai", "yes", "--flip")[0], 2)
        run("calibrate", "log", "a", "--est", "10", "--conf", "0.5", "--ai", "yes")
        self.assertEqual(run("calibrate", "close", "T9", "--actual", "5", "--good", "yes")[0], 2)
        run("calibrate", "close", "T1", "--actual", "5", "--good", "yes")
        self.assertEqual(run("calibrate", "close", "T1", "--actual", "5", "--good", "yes")[0], 2)              # closed twice

    def test_flip_records_the_coin_and_both_arms_occur(self):
        arms = set()
        for i in range(40):
            _, out, _ = run("calibrate", "log", "t%d" % i, "--est", "5", "--conf", "0.5", "--flip"); arms.add("USE AI" in out)
        self.assertEqual(arms, {True, False})
        self.assertTrue(all(e["by"] == "flip" for e in pr.events()))


def statistics_median(xs):
    import statistics; return statistics.median(xs)


if __name__ == "__main__":
    unittest.main()
