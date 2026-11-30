#!/usr/bin/env python3
"""Mutation check for done-gate: every hand-written mutant (an exact old -> new text swap in a script) must be CAUGHT by that script's tests.
  python3 tests/planted_bugs.py [mutants/<script>.yaml ...]     needs pyyaml (the skill needs it anyway); JOBS=N sets parallelism
Each mutant runs in its own throwaway copy of the skill directory. Survivors (tests still pass) and stale mutants (`old` no longer matches exactly once)
fail the run; fix a survivor by adding a test, never by deleting the mutant. The unmutated copy must pass first, else every mutant would look killed."""
import concurrent.futures, glob, os, shutil, site, subprocess, sys, tempfile
import yaml
SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "mutants")

def run_copy(target, new_src, tests):
    tmp = tempfile.mkdtemp()
    try:
        dst = os.path.join(tmp, "skill"); shutil.copytree(SKILL, dst, ignore=SKIP)
        with open(os.path.join(dst, target), "w") as fh: fh.write(new_src)
        env = {**os.environ, "HOME": tmp, "PYTHONUSERBASE": site.getuserbase(), "PYTHONDONTWRITEBYTECODE": "1"}   # HOME is a scratch dir so a mutant cannot touch the real one
        for k in ("DONE_GATE_CONFIG", "DONE_GATE_STATE", "BRAIN_DIR"): env.pop(k, None)
        r = subprocess.run([sys.executable, tests], cwd=dst, env=env, capture_output=True, text=True, timeout=300)
        return r.returncode == 0, r.stdout + r.stderr
    except subprocess.TimeoutExpired: return False, "timeout"     # a mutant that hangs the tests is caught
    finally: shutil.rmtree(tmp, ignore_errors=True)

def check(spec_path):
    with open(spec_path) as fh: spec = yaml.safe_load(fh)
    target, tests, mutants = spec["target"], spec["tests"], spec["mutants"]
    with open(os.path.join(SKILL, target)) as fh: src = fh.read()
    ok, out = run_copy(target, src, tests)
    if not ok: print(f"{target}: baseline FAILS in a clean copy:\n{out[-1500:]}"); return False
    stale = [m["id"] for m in mutants if src.count(m["old"]) != 1]
    live = [m for m in mutants if m["id"] not in stale]
    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS") or min(8, os.cpu_count() or 1))) as ex:
        results = list(ex.map(lambda m: run_copy(target, src.replace(m["old"], m["new"]), tests)[0], live))
    survivors = [m["id"] for m, passed in zip(live, results) if passed]
    print(f"{target}: {len(live) - len(survivors)}/{len(mutants)} mutants killed; survivors={survivors or 'none'}; stale={stale or 'none'}")
    return not survivors and not stale

if __name__ == "__main__":
    specs = sys.argv[1:] or sorted(glob.glob(os.path.join(SKILL, "tests", "mutants", "*.yaml")))
    sys.exit(0 if all([check(p) for p in specs]) else 1)
