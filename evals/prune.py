#!/usr/bin/env python3
"""Rule pruning: which skill rules still earn their place? (free, deterministic; the model arms cost tokens)

Rules written to steer a weaker model can become a constraint on a stronger one. The claims registry
(evals/claims/*.json) already classifies every quoted rule. This tool turns that into a pruning queue:

  python3 evals/prune.py list                    keep (enforced by code) vs review (behaviour-only: kind gap/model/policy)
  python3 evals/prune.py ablate SKILL CLAIM --out DIR
                                                 copy skills/SKILL without the claim's quoted text into DIR/SKILL, to
                                                 load as the candidate arm (skill_ab.py --with-path / outcome arms)

Policy: a `witness`/`tool` claim is backed by an executable check: keep. A `gap`/`model`/`policy` claim is only text
steering the agent: after each model release, ablate it, run the same outcome task with and without it, and delete the
rule unless the full skill beats the ablated one (outcome/verdict.py). Record the model id with the result.
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CLAIMS_DIR = os.path.join(HERE, "claims")
KEEP = {"witness", "tool"}


def load_claims():
    out = {}
    for p in sorted(glob.glob(os.path.join(CLAIMS_DIR, "*.json"))):
        doc = json.load(open(p))
        out[doc["skill"]] = doc["claims"]
    return out


def classify(claim):
    return "keep" if claim["kind"] in KEEP else "review"


def quote_regex(quote):
    return re.compile(r"\s+".join(re.escape(w) for w in quote.split()))


def ablate(skill, claim_id, out_dir):
    claims = load_claims().get(skill)
    if claims is None:
        raise SystemExit(f"prune: no claims for skill {skill!r}")
    claim = next((c for c in claims if c["id"] == claim_id), None)
    if claim is None:
        raise SystemExit(f"prune: no claim {claim_id!r} in {skill}")
    if classify(claim) == "keep":
        raise SystemExit(f"prune: {skill}/{claim_id} is {claim['kind']}: enforced by code, not a pruning candidate")
    src, dst = os.path.join(ROOT, "skills", skill), os.path.join(out_dir, skill)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("evals", "tests", "__pycache__"))
    rx, hits = quote_regex(claim["quote"]), 0
    for p in glob.glob(os.path.join(dst, "**", "*.md"), recursive=True):
        text = open(p, encoding="utf-8").read()
        new, n = rx.subn("", text)
        if n:
            hits += n
            open(p, "w", encoding="utf-8").write(new)
    if hits == 0:
        shutil.rmtree(dst)
        raise SystemExit(f"prune: quote not found verbatim in skills/{skill} (claims quotes may differ in markdown): {claim['quote'][:80]!r}")
    return dst, hits


def cmd_list():
    keep = review = 0
    for skill, claims in load_claims().items():
        rows = [c for c in claims if classify(c) == "review"]
        keep += len(claims) - len(rows)
        review += len(rows)
        for c in rows:
            print(f"review  {skill}/{c['id']}  [{c['kind']}]  {c['quote'][:90]}")
    print(f"\n{keep} claims enforced by code (keep); {review} behaviour-only claims to ablate after each model release")


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    a = sub.add_parser("ablate")
    a.add_argument("skill"), a.add_argument("claim"), a.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "list":
        cmd_list()
    else:
        dst, hits = ablate(args.skill, args.claim, args.out)
        print(f"wrote {dst} (removed {hits} occurrence(s)); load it as the candidate arm")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
