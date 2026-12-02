#!/usr/bin/env python3
"""spec-first: record a person's result for a manual check. Stdlib only.

  attest.py record EVIDENCE_DIR C<n> PASS|FAIL --by NAME [--note TEXT]
  attest.py show EVIDENCE_DIR                 the valid attestations, as markdown (review.sh puts them in the brief)

Only the person who did the check records it, under their own name: ask the user, then run this with the
name they give. The agent never attests for itself.

An attestation is bound to the evidence it was made against (the diff hash and the spec hash). After any change to
the diff or the spec, evidence.py writes new evidence, the old attestations no longer match, and verdict.py blocks
DONE until the checks are redone.
Exit 0 recorded or shown, 2 bad input.
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec as S  # noqa: E402

FILE = "attest.json"


def binding(data):
    return {"diff_sha": data["diff_sha"], "spec_hash": data["spec_hash"]}


def load(evdir, data):
    """-> ({check id: {result, by, note}}, problem or None). No file: ({}, None). A problem means none count."""
    path = os.path.join(evdir, FILE)
    if not os.path.exists(path): return {}, None
    try: att = json.loads(S.read(path))
    except (S.SpecError, ValueError) as e: return {}, f"attestations unreadable: {e}"
    if not isinstance(att, dict) or {k: att.get(k) for k in binding(data)} != binding(data):
        return {}, "STALE: manual-check attestations were made against different evidence (the diff or the spec changed); redo them with attest.py"
    manual = {c["id"] for c in data["checks"] if c["kind"] == "manual"}
    out = {}
    for cid, a in sorted((att.get("checks") or {}).items()):
        who = str(a.get("by", "")).strip() if isinstance(a, dict) else ""
        if not isinstance(a, dict) or cid not in manual or a.get("result") not in ("PASS", "FAIL") or not who:
            return {}, f"attestation for {cid} is invalid (not a manual check of this spec, result not PASS/FAIL, or no name)"
        out[cid] = {"result": a["result"], "by": who, "note": str(a.get("note", "")).strip()}
    return out, None


def evidence(evdir):
    try: return json.loads(S.read(os.path.join(evdir, "evidence.json")))
    except (S.SpecError, ValueError) as e:
        print(f"error: {e}"); sys.exit(2)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1], add_help=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record"); r.add_argument("dir"); r.add_argument("check"); r.add_argument("result", choices=["PASS", "FAIL"])
    r.add_argument("--by", required=True); r.add_argument("--note", default="")
    s = sub.add_parser("show"); s.add_argument("dir")
    a = ap.parse_args(argv)
    data = evidence(a.dir)
    if a.cmd == "show":
        att, problem = load(a.dir, data)
        if problem: print(problem, file=sys.stderr)
        covers = {c["id"]: c["covers"] for c in data["checks"]}
        for cid, v in att.items():
            print(f"- {cid} [{', '.join(covers[cid])}]: {v['result']}, done by {v['by']}" + (f" ({v['note']})" if v["note"] else ""))
        return 0
    cid = a.check.upper()
    row = next((c for c in data["checks"] if c["id"] == cid), None)
    if row is None or row["kind"] != "manual":
        print(f"error: {cid} is not a manual check of this spec (command checks are run by evidence.py)"); return 2
    if not a.by.strip():
        print("error: --by must name the person who did the check"); return 2
    existing, _problem = load(a.dir, data)   # stale or invalid earlier attestations are dropped, not carried over
    existing[cid] = {"result": a.result, "by": a.by.strip(), "note": a.note.strip()}
    with open(os.path.join(a.dir, FILE), "w", encoding="utf-8") as f:
        json.dump({**binding(data), "checks": existing}, f, indent=1, sort_keys=True); f.write("\n")
    print(f"attested {cid} {a.result} by {a.by.strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
