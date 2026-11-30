#!/usr/bin/env python3
"""Draft a done-gate entry for a repo from the commands it already defines. Prints YAML to stdout and the provenance of every check to stderr;
never writes a config (review it, then merge it into your trusted gates.yaml). Sources, in priority order:
  1. scripts the repo's own AGENTS.md / CLAUDE.md name (`scripts/foo.sh`): when any exist they REPLACE manifest guesses, because the repo told us its commands
  2. package.json scripts (+ lockfile -> package manager), Makefile targets, go.mod, Cargo.toml, Package.swift, pytest/ruff/mypy config
  3. executable scripts/*.sh named like a check (check*, test*, host-test*, verify*, lint*, typecheck*, build*), added when the docs name none
Never picked: ci, install, gen, setup, release, deploy, publish, clean scripts. Detection only reads files; it never runs anything unless --trial.
  detect.py [DIR] [--trial]   --trial runs each detected check once (120s cap each) and reports pass/fail and seconds on stderr, so a wrong or slow guess shows
                              before it gates you (a Stop gate that takes minutes gets disabled)."""
import json, os, re, subprocess, sys, time
import yaml
NPM_DEFAULT_TEST = re.compile(r"no test specified")
JS_LINT_GLOBS = ("*.ts", "*.tsx", "*.js", "*.jsx", "*.mjs")
DOC_FILES = ("AGENTS.md", "CLAUDE.md")
DOC_SCRIPT = re.compile(r"`(?:\./)?(scripts/[\w.-]+\.sh)\b[^`]*`")
NAMED_SCRIPT = re.compile(r"^(check|test|host-test|verify|lint|typecheck|build)")
SKIP_SCRIPT = re.compile(r"^(ci|install|gen|setup|release|deploy|publish|clean)")
TRIAL_CAP, SLOW = 120, 60

def read(path):
    try:
        with open(path, errors="ignore") as fh: return fh.read()
    except OSError: return ""

def node(d):
    pkg = read(os.path.join(d, "package.json"))
    if not pkg: return [], []
    try: data = json.loads(pkg)
    except ValueError: return [], []
    if not isinstance(data, dict): return [], []
    scripts = data.get("scripts") or {}
    pm = next((m for f, m in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"), ("bun.lockb", "bun")) if os.path.exists(os.path.join(d, f))), "npm")
    run = lambda name: [pm, "run", name]
    checks = []
    for name in ("typecheck", "type-check", "tsc"):
        if name in scripts: checks.append({"name": "typecheck", "cmd": run(name)}); break
    t = scripts.get("test")
    if t and not NPM_DEFAULT_TEST.search(t): checks.append({"name": "test", "cmd": [pm, "test"] if pm == "npm" else run("test")})
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
    lint = []
    if "@biomejs/biome" in deps or os.path.exists(os.path.join(d, "biome.json")): lint = [{"glob": g, "cmd": ["npx", "biome", "check", "{file}"]} for g in JS_LINT_GLOBS]
    elif "eslint" in deps or any(f.startswith(("eslint.config", ".eslintrc")) for f in os.listdir(d)): lint = [{"glob": g, "cmd": ["npx", "eslint", "{file}"]} for g in JS_LINT_GLOBS]
    return checks, lint

def make(d, have):
    targets = set(re.findall(r"^([A-Za-z][\w-]*)\s*:(?!=)", read(os.path.join(d, "Makefile")), re.M))
    return [{"name": t, "cmd": ["make", t]} for t in ("typecheck", "test", "check") if t in targets and t not in have]

def other(d):
    has = lambda f: os.path.exists(os.path.join(d, f))
    checks, lint = [], []
    if has("go.mod"): checks += [{"name": "vet", "cmd": ["go", "vet", "./..."]}, {"name": "test", "cmd": ["go", "test", "./..."]}]
    if has("Cargo.toml"): checks += [{"name": "check", "cmd": ["cargo", "check"]}, {"name": "test", "cmd": ["cargo", "test"]}]
    if has("Package.swift"): checks += [{"name": "build", "cmd": ["swift", "build"]}, {"name": "test", "cmd": ["swift", "test"]}]
    py = read(os.path.join(d, "pyproject.toml")) + read(os.path.join(d, "pytest.ini")) + read(os.path.join(d, "tox.ini"))
    if "pytest" in py or has("pytest.ini"): checks.append({"name": "test", "cmd": ["python3", "-m", "pytest", "-q"]})
    if "[tool.mypy]" in py: checks.append({"name": "typecheck", "cmd": ["python3", "-m", "mypy", "."]})
    if "[tool.ruff" in py or has("ruff.toml"): lint.append({"glob": "*.py", "cmd": ["ruff", "check", "{file}"]})
    return checks, lint

def script_checks(d):
    """(declared, named): usable scripts/*.sh named by AGENTS.md/CLAUDE.md, and those merely named like a check. Each is a check dict, source note."""
    def usable(rel):
        stem = os.path.basename(rel)[:-3]
        return os.path.isfile(os.path.join(d, rel)) and os.access(os.path.join(d, rel), os.X_OK) and not SKIP_SCRIPT.match(stem)
    check = lambda rel: {"name": os.path.basename(rel)[:-3], "cmd": [rel]}
    declared, seen = [], set()
    for doc in DOC_FILES:
        for rel in DOC_SCRIPT.findall(read(os.path.join(d, doc))):
            if rel not in seen and usable(rel): seen.add(rel); declared.append((check(rel), f"{rel} <- {doc}"))
    folder = os.path.join(d, "scripts")
    names = sorted(f for f in os.listdir(folder)) if os.path.isdir(folder) else []
    named = [(check(f"scripts/{f}"), f"scripts/{f} (named like a check)") for f in names
             if f.endswith(".sh") and f"scripts/{f}" not in seen and NAMED_SCRIPT.match(f) and usable(f"scripts/{f}")]
    return declared, named

def analyse(d):
    """(entry, notes): entry has `checks` and optionally `lint`; notes say where each check came from and what was dropped."""
    checks, lint = node(d)
    checks += make(d, {c["name"] for c in checks})
    oc, ol = other(d); checks += oc; lint += ol
    declared, named = script_checks(d)
    notes = []
    if declared:
        if checks: notes.append("dropped manifest guesses in favour of scripts the docs name: " + ", ".join(" ".join(c["cmd"]) for c in checks))
        checks = [c for c, _ in declared]; notes += [f"check {c['name']}: {src}" for c, src in declared]
        if named: notes.append("present but not named by the docs (not added): " + ", ".join(src.split(" ")[0] for _, src in named))
    else:
        notes += [f"check {c['name']}: {' '.join(c['cmd'])}" for c in checks]
        for c, src in named: checks.append(c); notes.append(f"check {c['name']}: {src}")
    entry = {}
    if checks: entry["checks"] = checks
    if lint: entry["lint"] = lint
    return entry, notes

def detect(d):
    """Entry dict (`checks`, optionally `lint`) for the repo at d; empty dict when nothing recognisable."""
    return analyse(d)[0]

def trial(d, entry):
    for c in entry.get("checks", []):
        t = time.time()
        try: r = subprocess.run(c["cmd"], cwd=d, capture_output=True, text=True, timeout=TRIAL_CAP); verdict = "pass" if r.returncode == 0 else f"FAIL (exit {r.returncode})"
        except subprocess.TimeoutExpired: verdict = f"FAIL (over {TRIAL_CAP}s: too slow for a stop gate)"
        except OSError as e: verdict = f"FAIL ({e})"
        secs = time.time() - t
        print(f"trial {c['name']}: {verdict}, {secs:.0f}s" + (f"; SLOW (>{SLOW}s): consider dropping it or raising `timeout`" if secs > SLOW and verdict == "pass" else ""), file=sys.stderr)

def main(argv):
    d = os.path.abspath(next((a for a in argv if not a.startswith("--")), "."))
    entry, notes = analyse(d)
    if not entry: print(f"# nothing recognised in {d}: write checks by hand (see gates.example.yaml)", file=sys.stderr); return 1
    for n in notes: print(f"# {n}", file=sys.stderr)
    if "--trial" in argv: trial(d, entry)
    print("# DRAFT: review, then merge into your trusted gates.yaml")
    print(yaml.safe_dump({"repos": {os.path.basename(d): entry}}, sort_keys=False, default_flow_style=None), end="")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
