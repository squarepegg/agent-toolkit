#!/usr/bin/env python3
"""ai-practice: check the evidence behind the practices, review weekly counts against your own baseline, calibrate your predictions.
Stdlib only, no model, no network. Advisory: nothing here blocks anything.

  practice.py rubric [--file rubric.json]              every item needs a source, a tier, and a verified flag; exit 1 on a problem
  practice.py review COUNTS.json [--file rubric.json]  weekly counts vs your baseline: HOLD / WATCH / DRIFT per practice, one experiment
  practice.py calibrate log LABEL --est MIN --conf 0-1 [--ai yes|no | --flip]   BEFORE the task: estimate, confidence, AI or not
  practice.py calibrate close ID --actual MIN --good yes|no                      AFTER the task
  practice.py calibrate refuse LABEL                    a task you did not give the no-AI arm because you did not want to do it without AI
  practice.py calibrate report                          Brier score, estimate error, AI vs no-AI, refusals

COUNTS.json: {"weeks": [{"week": "2026-W48", "metrics": {"verify_rate": 0.4, "approval_run_max": 2.0, ...}}, ...]} oldest first.
Missing or null metric = no data. State in $AI_PRACTICE_HOME (default ~/.local/share/ai-practice)."""
import argparse, datetime, json, os, secrets, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RUBRIC = os.path.join(os.path.dirname(HERE), "rubric.json")
TIERS = ("A", "B", "C", "D")
BASELINE_WEEKS, MIN_BASELINE = 8, 4
MIN_CALIBRATION = 20


class Refusal(Exception):
    pass


def load_rubric(path):
    try:
        with open(path) as f:
            return json.load(f)["items"]
    except (OSError, ValueError, KeyError) as e:
        raise Refusal("cannot read rubric %s: %s" % (path, e))


def rubric_problems(items):
    out, seen = [], set()
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            out.append("#%d: item must be an object" % i); continue
        tag = it.get("id") if isinstance(it.get("id"), str) and it["id"].strip() else "#%d" % i
        if tag.startswith("#"):
            out.append("%s: id missing" % tag)
        if tag in seen:
            out.append("%s: duplicate id" % tag)
        seen.add(tag)
        for k in ("practice", "caveat", "experiment"):
            if not (isinstance(it.get(k), str) and it[k].strip()):
                out.append("%s: %s missing" % (tag, k))
        if it.get("tier") not in TIERS:
            out.append("%s: tier must be one of %s" % (tag, "".join(TIERS)))
        if not isinstance(it.get("verified"), bool):
            out.append("%s: verified must be true or false" % tag)
        if not (isinstance(it.get("source"), str) and it["source"].startswith("https://")):
            out.append("%s: source must be an https URL" % tag)
        if it.get("better") not in ("up", "down", "none"):
            out.append("%s: better must be up, down or none" % tag)
        if it.get("metric") is not None and not (isinstance(it.get("floor"), (int, float)) and it["floor"] > 0) and it.get("better") != "none":
            out.append("%s: a flagged metric needs a floor above 0" % tag)
    return out


def cmd_rubric(a):
    items = load_rubric(a.file)
    problems = rubric_problems(items)
    for p in problems:
        print("rubric:", p)
    by = {t: sum(1 for i in items if isinstance(i, dict) and i.get("tier") == t) for t in TIERS}
    unverified = [i.get("id", "#?") for i in items if isinstance(i, dict) and i.get("verified") is False]
    print("%d items; tiers %s; leads (not verified): %s" % (len(items), " ".join("%s=%d" % kv for kv in by.items()), ", ".join(unverified) or "none"))
    return 1 if problems else 0


# ---------------------------------------------------------------- review

def worse_by(it, value, base):
    """How far `value` is on the wrong side of `base`; <= 0 means not worse."""
    return (base - value) if it["better"] == "up" else (value - base)


def week_status(it, weeks, idx):
    """-> ('flag', worse) | ('ok', worse) | ('nodata', None) | ('nobase', None) for the week at idx against the weeks before it."""
    vals = [(w.get("metrics") or {}).get(it["metric"]) for w in weeks]
    v = vals[idx]
    if not isinstance(v, (int, float)):
        return "nodata", None
    ref = [x for x in vals[max(0, idx - BASELINE_WEEKS):idx] if isinstance(x, (int, float))]
    if len(ref) < MIN_BASELINE:
        return "nobase", None
    w = worse_by(it, v, statistics.median(ref))
    return ("flag" if w >= it["floor"] - 1e-9 else "ok"), w


def review(items, weeks):
    """-> (rows, experiment). One row per metric item: (id, tier, verified, label, detail)."""
    rows, picks = [], []
    last = len(weeks) - 1
    for it in items:
        if it.get("metric") is None:
            continue
        if it["better"] == "none":   # report-only: shown as soon as there is a value, never compared with a baseline
            v = (weeks[last].get("metrics") or {}).get(it["metric"])
            label, detail = ("info", "%.3f" % v) if isinstance(v, (int, float)) else ("no data", "")
            rows.append((it["id"], it["tier"], it["verified"], label, detail))
            continue
        st, w = week_status(it, weeks, last)
        label, detail = {"nodata": ("no data", ""), "nobase": ("no baseline", "need %d earlier weeks" % MIN_BASELINE)}.get(st, (None, ""))
        if label is None:
            val = weeks[last]["metrics"][it["metric"]]
            prev = week_status(it, weeks, last - 1)[0] if last >= 1 else "nodata"
            label = ("DRIFT" if prev == "flag" else "WATCH") if st == "flag" else "HOLD"
            detail = "%.3f, worse than your median by %.3f (floor %.3f)" % (val, w, it["floor"]) if st == "flag" else "%.3f" % val
            if label in ("DRIFT", "WATCH") and it["tier"] != "D" and it["verified"]:
                picks.append((0 if label == "DRIFT" else 1, TIERS.index(it["tier"]), len(picks), it))
        rows.append((it["id"], it["tier"], it["verified"], label, detail))
    picks.sort(key=lambda p: p[:3])
    if picks:
        return rows, picks[0][3]
    # Nothing flagged: still end with one experiment, from a verified tier A-C practice you cannot measure yet, else the best tier.
    unmeasured = {r[0] for r in rows if r[3] in ("no data", "no baseline")}
    elig = sorted((it for it in items if it["tier"] != "D" and it["verified"]),
                  key=lambda it: (0 if it.get("metric") is None or it["id"] in unmeasured else 1, TIERS.index(it["tier"])))
    return rows, (elig[0] if elig else None)


def cmd_review(a):
    items = load_rubric(a.file)
    problems = rubric_problems(items)   # a recommendation must obey the same evidence rules as `rubric`
    if problems:
        raise Refusal("rubric %s has problems (run `rubric --file` to see them): %s" % (a.file, "; ".join(problems[:3])))
    try:
        with open(a.counts) as f:
            weeks = json.load(f)["weeks"]
        assert isinstance(weeks, list) and weeks and all(isinstance(w, dict) for w in weeks)
    except (OSError, ValueError, KeyError, AssertionError) as e:
        raise Refusal("cannot read counts %s: %s" % (a.counts, e))
    rows, exp = review(items, weeks)
    print("week %s against your own median of up to %d earlier weeks (advisory: a flag is a lead, not a verdict)" % (weeks[-1].get("week", "?"), BASELINE_WEEKS))
    for id_, tier, ver, label, detail in rows:
        print("%-12s %-30s tier %s%s %s" % (label, id_, tier, "" if ver else " (lead)", detail))
    if exp:
        flagged = any(r[0] == exp["id"] and r[3] in ("DRIFT", "WATCH") for r in rows)
        print("\nExperiment for next week (%s, tier %s)%s: %s\n  source: %s\n  caveat: %s" % (
            exp["id"], exp["tier"], "" if flagged else ", nothing flagged so a practice you cannot measure yet", exp["experiment"], exp["source"], exp["caveat"]))
    else:
        print("\nNo verified tier A-C practice in this rubric, so no experiment to suggest.")
    return 0


# ---------------------------------------------------------------- calibration

def state_file():
    d = os.environ.get("AI_PRACTICE_HOME") or os.path.expanduser("~/.local/share/ai-practice")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "calibration.jsonl")


def events():
    p = state_file()
    if not os.path.exists(p):
        return []
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def append(ev):
    with open(state_file(), "a") as f:
        f.write(json.dumps(ev, sort_keys=True) + "\n")


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def cmd_log(a):
    if not 0 <= a.conf <= 1 or a.est <= 0:
        raise Refusal("--conf must be in [0, 1] and --est above 0")
    if a.flip == (a.ai is not None):
        raise Refusal("give exactly one of --ai yes|no (your choice) or --flip (a coin decides, after you logged the task)")
    ai = (secrets.randbits(1) == 1) if a.flip else a.ai == "yes"
    ids = [e["id"] for e in events() if e["type"] == "predict"]
    id_ = "T%d" % (len(ids) + 1)
    append({"type": "predict", "id": id_, "at": now(), "label": a.label, "est_min": a.est, "conf": a.conf, "ai": ai, "by": "flip" if a.flip else "choice"})
    print("%s: %s -> %s%s" % (id_, a.label, "USE AI" if ai else "NO AI", " (coin)" if a.flip else ""))
    return 0


def cmd_close(a):
    pred = [e for e in events() if e["type"] == "predict" and e["id"] == a.id]
    if not pred:
        raise Refusal("no task %s" % a.id)
    if any(e["type"] == "close" and e["id"] == a.id for e in events()):
        raise Refusal("%s is already closed" % a.id)
    if a.actual <= 0:
        raise Refusal("--actual must be above 0")
    append({"type": "close", "id": a.id, "at": now(), "actual_min": a.actual, "good": a.good == "yes"})
    print("closed %s" % a.id)
    return 0


def cmd_refuse(a):
    append({"type": "refuse", "at": now(), "label": a.label})
    print("recorded: you did not want to do this one without AI")
    return 0


def calibration(evs):
    preds = {e["id"]: e for e in evs if e["type"] == "predict"}
    done = [(preds[e["id"]], e) for e in evs if e["type"] == "close" and e["id"] in preds]
    out = {"n": len(done), "refused": sum(1 for e in evs if e["type"] == "refuse"), "open": len(preds) - len(done)}
    if done:
        out["brier"] = sum((p["conf"] - (1.0 if c["good"] else 0.0)) ** 2 for p, c in done) / len(done)
        out["overconfidence"] = sum(p["conf"] for p, c in done) / len(done) - sum(1.0 for p, c in done if c["good"]) / len(done)
        out["est_ratio"] = statistics.median(c["actual_min"] / p["est_min"] for p, c in done)
        for arm, key in ((True, "ai"), (False, "noai")):
            xs = [(p, c) for p, c in done if p["ai"] is arm]
            out[key] = {"n": len(xs)}
            if xs:
                out[key].update(est_ratio=statistics.median(c["actual_min"] / p["est_min"] for p, c in xs),
                                good=sum(1 for p, c in xs if c["good"]) / len(xs),
                                minutes=statistics.median(c["actual_min"] for p, c in xs))
    return out


def cmd_report(a):
    r = calibration(events())
    print("closed tasks: %d (open %d), refused no-AI tasks: %d" % (r["n"], r["open"], r["refused"]))
    if not r["n"]:
        return 0
    print("Brier %.3f (0 perfect; 0.25 = always saying 50%%); confidence minus success rate %+.2f; median actual/estimate %.2f" % (r["brier"], r["overconfidence"], r["est_ratio"]))
    for key, name in (("ai", "AI"), ("noai", "no AI")):
        g = r[key]
        print("  %-5s n=%d%s" % (name, g["n"], "" if not g["n"] else "  median %.0f min, actual/estimate %.2f, good %.0f%%" % (g["minutes"], g["est_ratio"], 100 * g["good"])))
    if r["n"] < MIN_CALIBRATION:
        print("n=%d is under %d: this is noise, not an effect size. Keep logging." % (r["n"], MIN_CALIBRATION))
    if r["refused"]:
        print("You declined %d tasks for the no-AI arm; the comparison is biased towards tasks you are happy to do without AI." % r["refused"])
    return 0


def main(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("rubric"); s.add_argument("--file", default=DEFAULT_RUBRIC); s.set_defaults(f=cmd_rubric)
    s = sub.add_parser("review"); s.add_argument("counts"); s.add_argument("--file", default=DEFAULT_RUBRIC); s.set_defaults(f=cmd_review)
    c = sub.add_parser("calibrate").add_subparsers(dest="sub", required=True)
    s = c.add_parser("log"); s.add_argument("label"); s.add_argument("--est", type=float, required=True); s.add_argument("--conf", type=float, required=True)
    s.add_argument("--ai", choices=("yes", "no")); s.add_argument("--flip", action="store_true"); s.set_defaults(f=cmd_log)
    s = c.add_parser("close"); s.add_argument("id"); s.add_argument("--actual", type=float, required=True); s.add_argument("--good", choices=("yes", "no"), required=True); s.set_defaults(f=cmd_close)
    s = c.add_parser("refuse"); s.add_argument("label"); s.set_defaults(f=cmd_refuse)
    s = c.add_parser("report"); s.set_defaults(f=cmd_report)
    a = p.parse_args(argv)
    try:
        return a.f(a)
    except Refusal as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
