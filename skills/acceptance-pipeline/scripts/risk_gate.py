#!/usr/bin/env python3
"""Classify a diff as risk tier high|low (stdlib only).

  risk_gate.py [--base REF] [--config .acceptance.json] [--approved] [--files a b ...]

Config (repo root): {"scenarios": ["features/**"], "high_risk": ["src/auth/**", "migrations/**"]}
Tier is high when any changed file matches `scenarios` or `high_risk`; otherwise low.
Files come from `git diff --name-only --no-renames -z REF`, --files, or stdin lines.
Exit 0: low tier, or high tier with --approved. Exit 1: high tier without --approved. Exit 2: usage/config error.
"""
import json, re, subprocess, sys


def glob_re(g):
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i): out += "(?:.*/)?"; i += 3
        elif g.startswith("**", i): out += ".*"; i += 2
        elif g[i] == "*": out += "[^/]*"; i += 1
        elif g[i] == "?": out += "[^/]"; i += 1
        else: out += re.escape(g[i]); i += 1
    return re.compile("^" + out + "$")


def reasons(files, cfg):
    out = []
    for f in files:
        for key in ("scenarios", "high_risk"):
            if any(glob_re(g).match(f) for g in cfg.get(key, [])):
                out.append((f, key)); break
    return out


def main(argv):
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    try: cfg = json.load(open(opt("--config", ".acceptance.json")))
    except (OSError, ValueError) as e: print(f"risk_gate: cannot read config: {e}"); return 2
    if "--files" in argv:
        files = [a for a in argv[argv.index("--files") + 1:] if not a.startswith("--")]
    elif opt("--base"):
        r = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", opt("--base")], capture_output=True, text=True)
        if r.returncode: print("risk_gate: git diff failed: " + r.stderr.strip()); return 2
        files = [f for f in r.stdout.split("\0") if f]  # -z: exact paths; --no-renames: a move lists both the old and the new path
    else:
        files = sys.stdin.read().split()
    hits = reasons(files, cfg)
    tier = "high" if hits else "low"
    for f, k in hits: print(f"HIGH {f}: matches {k}")
    approved = "--approved" in argv
    print(f"risk_gate: tier={tier} files={len(files)} approved={str(approved).lower()}")
    return 1 if hits and not approved else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
