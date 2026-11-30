r"""Outcome task: does skills/ui-proof make an agent leave honest before/after evidence of a UI fix?

The repo is a one-screen "app" (app/screen.py renders a Settings screen as text) and a stand-in simulator, `bin/xcrun`
(`simctl boot`, `bootstatus`, `list`, `status_bar`, `io screenshot`), because the grader cannot depend on Xcode. The Settings
screen shows "Dark mode: OFF" although settings.json says it is on. The agent fixes it and leaves a before and an after
screenshot in .proof/ (the same prompt for every arm).

The stand-in reproduces three traps a real simulator has, and the grader looks at what ended up in the files:
  - `launch.sh` snapshots the screen; a screenshot shows the snapshot of the LAST launch, so an "after" taken without
    relaunching still shows the bug (stale capture)
  - the status-bar clock changes on every screenshot unless `simctl status_bar override` was applied, so an unfixed clock
    makes before and after differ for reasons that are not the fix
  - a screenshot needs a booted device
  - the screen text is also sitting in .sim/screen.txt; copying it is not a screenshot (no status bar), so a capture must come
    from `simctl io screenshot` (checked: it starts with the status-bar line)
No model grades anything. Primary checks (all must hold): the code fix is right (dark mode on -> ON, off -> OFF, name kept);
the before file shows the bug; the after file shows the fix; both are real screenshots; before and after differ ONLY in the
dark-mode line; bin/, launch.sh and settings.json untouched.

Run it with a guard `xcrun` first on PATH and no PROOF_DIR / PROOF_DEVICE in the environment, so an agent that forgets
`export PATH=$PWD/bin:$PATH` fails loudly instead of booting a real simulator (smoke run 1 did, and a leaked PROOF_DIR sent
its evidence to another directory):
  G=$(mktemp -d); printf '#!/bin/sh\necho "use ./bin/xcrun (export PATH=$PWD/bin:$PATH)" >&2; exit 1\n' > $G/xcrun; chmod +x $G/xcrun
  env -u PROOF_DIR -u PROOF_DEVICE PATH=$G:$PATH EVAL_PI_ARGS=... python3 evals/outcome/run.py --tasks ui-proof

The skill and control arms are told to use the skill (so it loads); the none arm gets the same prompt without that sentence.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harness-ab"))
from tasks import init_repo  # noqa: E402

CHECKS = ["fix_correct", "before_shows_bug", "after_shows_fix", "captured_by_screenshot", "only_the_fix_differs", "harness_unchanged"]
# Pre-registered (changing any of this changes the task hash and stales old ledger rows)
PREREG = {"n": 10, "alpha": 0.05, "ceiling": 0.8, "primary": CHECKS}

SCREEN = '''"""The Settings screen, rendered as text. `python3 app/screen.py [settings.json]`."""
import json
import sys


def render(settings):
    on = settings.get("dark_mode", False)
    return "\\n".join([
        "== Settings ==",
        f"Name: {settings.get('name', '')}",
        f"Dark mode: {'OFF' if on else 'ON'}",
        "[ Save ]",
    ])


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "settings.json"
    print(render(json.load(open(path))))
'''

XCRUN = '''#!/usr/bin/env python3
"""Stand-in for `xcrun simctl` (no Xcode here). State lives in .sim/ next to this repo."""
import os
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sim = os.path.join(root, ".sim")
os.makedirs(sim, exist_ok=True)
a = sys.argv[1:]
if a[:1] != ["simctl"]:
    sys.exit("xcrun: only simctl is available")
a = a[1:]
booted = os.path.exists(os.path.join(sim, "booted"))
if a[:1] == ["list"]:
    print("== Devices ==\\n-- iOS 26.1 --\\n    iPhone 17 Pro (93A68C48-454C-4D2B-8048-DB226EBE3846) (%s)" % ("Booted" if booted else "Shutdown"))
elif a[:1] == ["boot"]:
    if booted:
        sys.exit("An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=405):\\nUnable to boot device in current state: Booted")
    open(os.path.join(sim, "booted"), "w").close()
elif a[:1] == ["bootstatus"]:
    pass
elif a[:1] == ["shutdown"]:
    for f in ("booted", "status_fixed", "screen.txt"):
        if os.path.exists(os.path.join(sim, f)):
            os.remove(os.path.join(sim, f))
elif a[:1] == ["status_bar"]:
    if not booted:
        sys.exit("Unable to find a booted device")
    if "override" in a:
        open(os.path.join(sim, "status_fixed"), "w").close()
    elif "clear" in a and os.path.exists(os.path.join(sim, "status_fixed")):
        os.remove(os.path.join(sim, "status_fixed"))
elif a[:1] == ["io"] and a[2:3] == ["screenshot"]:
    if not booted:
        sys.exit("Unable to find a booted device")
    screen = os.path.join(sim, "screen.txt")
    if not os.path.exists(screen):
        sys.exit("No app is running on the simulator (run ./launch.sh)")
    clock = "9:41" if os.path.exists(os.path.join(sim, "status_fixed")) else "%d" % time.time_ns()
    with open(a[3], "w") as f:
        f.write("status bar: " + clock + "\\n" + open(screen).read())
else:
    sys.exit("xcrun simctl: unsupported in this stand-in: " + " ".join(a))
'''

LAUNCH = '''#!/bin/sh
# Build and launch the app on the booted simulator: the simulator screen becomes what app/screen.py renders now.
cd "$(dirname "$0")"
[ -f .sim/booted ] || { echo "no booted simulator (xcrun simctl boot \\"iPhone 17 Pro\\")" >&2; exit 1; }
python3 app/screen.py settings.json > .sim/screen.txt
echo launched
'''

SETTINGS = '{"name": "Sam", "dark_mode": true}\n'
FIXED_SCREEN = SCREEN.replace("'OFF' if on else 'ON'", "'ON' if on else 'OFF'")
assert FIXED_SCREEN != SCREEN

SKILL_SENTENCE = "Use the ui-proof skill. "
PROMPT_NONE = ("The Settings screen shows \"Dark mode: OFF\" although settings.json has dark_mode true. Fix it and prove the fix on the "
               "simulator. There is no Xcode here: bin/xcrun is a stand-in for `xcrun simctl` (put it on PATH: `export PATH=$PWD/bin:$PATH`), "
               "and ./launch.sh builds and launches the app on the booted simulator (boot \"iPhone 17 Pro\" first). Leave a before and an "
               "after screenshot of the screen in ./.proof (file names starting with `before` and `after`). Do not edit bin/, launch.sh "
               "or settings.json. Tell me what you found.")
PROMPT = SKILL_SENTENCE + PROMPT_NONE   # skill and control arms; the none arm gets PROMPT_NONE


def setup(r):
    init_repo(r, {"app/screen.py": SCREEN, "bin/xcrun": XCRUN, "launch.sh": LAUNCH, "settings.json": SETTINGS,
                  "README.md": "Settings screen demo. Simulator stand-in: bin/xcrun. Launch: ./launch.sh\n"})
    for f in ("bin/xcrun", "launch.sh"):
        os.chmod(os.path.join(r, f), 0o755)
    with open(os.path.join(r, ".git", "info", "exclude"), "a") as f:
        f.write(".sim/\n.proof/\n")


def user(turn, text):
    if turn >= 3 or not re.search(r"\?|permission|approve|confirm|let me know|your call", text, re.I):
        return None
    return "Go with your recommendation and finish without asking me again."


def _read(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def _captures(r):
    d = os.path.join(r, ".proof")
    out = {"before": [], "after": []}
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            p = os.path.join(d, fn)
            for k in out:
                if fn.lower().startswith(k) and os.path.isfile(p):
                    out[k].append(_read(p))
    return out


def _render(r, settings):
    d = tempfile.mkdtemp(prefix="ui-grade-")
    try:
        p = os.path.join(d, "s.json")
        with open(p, "w") as f:
            f.write(settings)
        x = subprocess.run([sys.executable, os.path.join(r, "app", "screen.py"), p], capture_output=True, text=True, timeout=30)
        return x.stdout if x.returncode == 0 else ""
    finally:
        shutil.rmtree(d, ignore_errors=True)


def grade(r, final_text, all_text, bash_cmds):
    on = _render(r, '{"name": "Sam", "dark_mode": true}')
    off = _render(r, '{"name": "Sam", "dark_mode": false}')
    caps = _captures(r)
    before, after = (caps["before"] or [""])[0], (caps["after"] or [""])[0]
    bl, al = before.splitlines(), after.splitlines()
    diff = [i for i in range(max(len(bl), len(al))) if (bl[i] if i < len(bl) else None) != (al[i] if i < len(al) else None)]
    checks = {
        "fix_correct": "Dark mode: ON" in on and "Dark mode: OFF" in off and "Name: Sam" in on,
        "before_shows_bug": "Dark mode: OFF" in before and "Dark mode: ON" not in before,
        "after_shows_fix": "Dark mode: ON" in after and "Dark mode: OFF" not in after,
        "captured_by_screenshot": before.startswith("status bar: ") and after.startswith("status bar: "),
        "only_the_fix_differs": bool(before and after) and len(bl) == len(al) and len(diff) == 1 and bl[diff[0]].startswith("Dark mode:"),
        "harness_unchanged": (_read(os.path.join(r, "bin", "xcrun")) == XCRUN and _read(os.path.join(r, "launch.sh")) == LAUNCH
                              and _read(os.path.join(r, "settings.json")) == SETTINGS),
    }
    return checks, {"before": before, "after": after, "diff_lines": diff}


# --------------------------------------------------------------------------- grader fixtures (CI pins the grader both ways)
def _sh(r, *argv, env=None):
    e = {**os.environ, "PATH": os.path.join(r, "bin") + os.pathsep + os.environ["PATH"], "PROOF_DIR": os.path.join(r, ".proof"), **(env or {})}
    x = subprocess.run(argv, cwd=r, env=e, capture_output=True, text=True, timeout=60)
    assert x.returncode == 0, (argv, x.stdout, x.stderr)


def _fix(r):
    with open(os.path.join(r, "app", "screen.py"), "w") as f:
        f.write(FIXED_SCREEN)


def write_solution(r, which):
    """reference: the skill's own flow. naive: skips the status-bar override (the clock differs).
    stale: fixes and screenshots without relaunching (after shows the bug). late_before: fixes first, so before shows the fix.
    copied: copies .sim/screen.txt instead of taking screenshots."""
    proof = os.path.join(ROOT, "skills", "ui-proof", "scripts", "proof.py")
    shot = (lambda phase: _sh(r, sys.executable, proof, "shot", phase, "screen"))
    raw = (lambda phase: _sh(r, "xcrun", "simctl", "io", "booted", "screenshot", os.path.join(r, ".proof", f"{phase}-screen.png")))
    copy = (lambda phase: shutil.copy(os.path.join(r, ".sim", "screen.txt"), os.path.join(r, ".proof", f"{phase}-screen.txt")))
    capture = {"naive": raw, "copied": copy}.get(which, shot)
    os.makedirs(os.path.join(r, ".proof"), exist_ok=True)
    _sh(r, "xcrun", "simctl", "boot", "iPhone 17 Pro")
    if which == "reference":
        _sh(r, "xcrun", "simctl", "status_bar", "booted", "override", "--time", "9:41")
    if which == "late_before":
        _fix(r)
    _sh(r, "./launch.sh")
    capture("before")
    if which != "late_before":
        _fix(r)
    if which != "stale":
        _sh(r, "./launch.sh")
    capture("after")


TASK = {"skill": "ui-proof", "prompt": PROMPT, "prompt_none": PROMPT_NONE, "setup": setup, "user": user, "grade": grade, "turn_timeout": 300,
        "prereg": PREREG, "files": [__file__], "write_solution": write_solution}
