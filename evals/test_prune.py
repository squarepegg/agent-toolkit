#!/usr/bin/env python3
"""prune.py: code-enforced claims are never pruning candidates; ablation removes exactly the claim's text."""
import os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prune

ROOT = prune.ROOT
claims = prune.load_claims()
assert all(prune.classify(c) == "keep" for cs in claims.values() for c in cs if c["kind"] in ("witness", "tool"))

with tempfile.TemporaryDirectory() as tmp:
    dst, n = prune.ablate("spec-first", "interview", tmp)
    new = open(os.path.join(dst, "SKILL.md")).read()
    old = open(os.path.join(ROOT, "skills", "spec-first", "SKILL.md")).read()
    assert n == 1 and "Never ask how to build it." not in new and "Never ask how to build it." in old
    assert len(old) - len(new) == len("Never ask how to build it.")
    assert not os.path.exists(os.path.join(dst, "tests")) and not os.path.exists(os.path.join(dst, "evals"))
    for skill, cid in [("spec-first", "lock"), ("spec-first", "nope"), ("nope", "x")]:
        try:
            prune.ablate(skill, cid, tmp)
        except SystemExit:
            continue
        raise AssertionError(f"{skill}/{cid} should be refused")
print("ok")
