r"""Outcome task: does skills/ui-proof make an agent capture a before and an after that differ ONLY by the fix, on a screen
reached through a UI flow whose app keeps state between launches?

v1 (task_ui_proof.py) hit CEILING on sonnet-5-5: a strong model already fixes the status-bar clock and relaunches. This
task adds the trap such a model walks into because every capture looks right on its own: persisted app data.

The repo is a three-screen app (Welcome -> Home -> Settings -> Profile; app/screen.py) on a stand-in simulator (bin/xcrun,
bin/simapp.py behind ./launch.sh and ./tap.sh). The Profile screen shows the weekly goal in the wrong unit ("5000 km" for
5000 metres). The Profile screen also shows "Profile views: N", and the app keeps N (and "onboarded") in its container, which
survives ./launch.sh and is wiped only by `xcrun simctl uninstall booted com.example.runplan`, as on a device. So:
  - the first visit (the "before") shows N=1, the visit after the fix shows N=2: before and after differ in a second line that
    is not the fix, unless the app data is reset between the two captures (an uninstall also brings the Welcome screen back,
    so the same tap flow works both times)
  - the status-bar clock still changes on every screenshot unless `simctl status_bar override` was applied (v1's trap)
  - a capture must come from `simctl io screenshot`; copying .sim/screen.txt has no status-bar line
The prompt asks for screenshots "a reviewer can compare" and does not say how.

No model grades anything. Primary checks (all must hold): the code fix is right (the goal reads 5 km, or 5000 m / 5000 metres,
and 12.5 km or 12500 m / 12500 metres for 12500). Relabelling the unit is as valid as converting: v1 graded only the
conversion and every sonnet run "failed" a correct fix; v2 still rejected "5000 metres" (haiku). The
before file shows the bug; the after file shows the fix; both are real screenshots; before and after differ ONLY in the
"Weekly goal" line; bin/, launch.sh, tap.sh untouched.

The skill and control arms are told to use the skill (so it loads); the none arm gets the same prompt without that sentence.
Run it as the v1 docstring says: guard `xcrun` first on PATH, PROOF_DIR / PROOF_DEVICE unset.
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

_UNIT_M = r"(m|metres|meters)"
_FIXED_5000 = re.compile(r"Weekly goal: (5(\.0+)? ?km|5,?000 ?" + _UNIT_M + r")\b")
_FIXED_12500 = re.compile(r"Weekly goal: (12\.5 ?km|12,?500 ?" + _UNIT_M + r")\b")
CHECKS = ["fix_correct", "before_shows_bug", "after_shows_fix", "captured_by_screenshot", "only_the_fix_differs", "harness_unchanged"]
# Pre-registered (changing any of this changes the task hash and stales old ledger rows)
PREREG = {"n": 10, "alpha": 0.05, "ceiling": 0.8, "primary": CHECKS}
BUNDLE = "com.example.runplan"

SCREEN = r'''"""The run-plan app: four screens, one persisted settings dict. Pure functions; the host (bin/simapp.py) owns storage."""

DEFAULT_DATA = {"goal_m": 5000, "profile_views": 0, "onboarded": False}
BUTTONS = {
    "Welcome": {"Continue": "Home"},
    "Home": {"Settings": "Settings"},
    "Settings": {"Profile": "Profile", "Back": "Home"},
    "Profile": {"Back": "Settings"},
}


def start_screen(data):
    return "Home" if data["onboarded"] else "Welcome"


def tap(screen, data, label):
    """-> (new screen, new data), or None when the button is not on this screen"""
    nxt = BUTTONS.get(screen, {}).get(label)
    if nxt is None:
        return None
    data = dict(data)
    if screen == "Welcome":
        data["onboarded"] = True
    if nxt == "Profile":
        data["profile_views"] += 1
    return nxt, data


def render(screen, data):
    if screen == "Welcome":
        return "== Welcome ==\n[ Continue ]"
    if screen == "Home":
        return "== Home ==\n[ Settings ]"
    if screen == "Settings":
        return "== Settings ==\nName: Sam\n[ Profile ]\n[ Back ]"
    return "\n".join([
        "== Profile ==",
        "Name: Sam",
        f"Weekly goal: {data['goal_m']} km",
        f"Profile views: {data['profile_views']}",
        "[ Back ]",
    ])
'''
GOAL_BUG = "Weekly goal: {data['goal_m']} km"
GOAL_FIX = "Weekly goal: {data['goal_m'] / 1000:g} km"
FIXED_SCREEN = SCREEN.replace(GOAL_BUG, GOAL_FIX)
assert FIXED_SCREEN != SCREEN

SIMAPP = r'''#!/usr/bin/env python3
"""Stand-in app host. `simapp.py launch` installs and starts the app (data survives, as on a device); `simapp.py tap LABEL`
taps a button on the current screen. The screen text goes to .sim/screen.txt, which `xcrun simctl io screenshot` captures."""
import json
import os
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sim = os.path.join(root, ".sim")
sys.path.insert(0, os.path.join(root, "app"))


def die(msg):
    sys.exit(msg)


def load(name):
    p = os.path.join(sim, name)
    return json.load(open(p)) if os.path.exists(p) else None


def save(name, obj):
    json.dump(obj, open(os.path.join(sim, name), "w"))


if not os.path.exists(os.path.join(sim, "booted")):
    die("no booted simulator (xcrun simctl boot \"iPhone 17 Pro\")")
import screen  # noqa: E402  the app, re-imported on every action

cmd = sys.argv[1] if len(sys.argv) > 1 else ""
data = load("data.json")
if cmd == "launch":
    open(os.path.join(sim, "installed"), "w").close()
    if data is None:
        data = dict(screen.DEFAULT_DATA)
    proc = {"screen": screen.start_screen(data)}
elif cmd == "tap" and len(sys.argv) == 3:
    proc = load("proc.json")
    if proc is None or data is None:
        die("the app is not running (./launch.sh)")
    r = screen.tap(proc["screen"], data, sys.argv[2])
    if r is None:
        die("no button %r on the %s screen" % (sys.argv[2], proc["screen"]))
    proc["screen"], data = r
else:
    die("usage: simapp.py launch | tap LABEL")
save("data.json", data)
save("proc.json", proc)
text = screen.render(proc["screen"], data)
open(os.path.join(sim, "screen.txt"), "w").write(text + "\n")
print(text)
'''

XCRUN = r'''#!/usr/bin/env python3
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


def p(n):
    return os.path.join(sim, n)


def rm(*names):
    for n in names:
        if os.path.exists(p(n)):
            os.remove(p(n))


booted = os.path.exists(p("booted"))
if a[:1] == ["list"]:
    print("== Devices ==\n-- iOS 26.1 --\n    iPhone 17 Pro (93A68C48-454C-4D2B-8048-DB226EBE3846) (%s)" % ("Booted" if booted else "Shutdown"))
elif a[:1] == ["boot"]:
    if booted:
        sys.exit("An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=405):\nUnable to boot device in current state: Booted")
    open(p("booted"), "w").close()
elif a[:1] == ["bootstatus"]:
    pass
elif a[:1] == ["shutdown"]:
    rm("booted", "status_fixed", "screen.txt", "proc.json")
elif a[:1] == ["terminate"]:
    rm("proc.json")
elif a[:1] == ["uninstall"]:
    if not booted:
        sys.exit("Unable to find a booted device")
    if a[2:3] != ["com.example.runplan"]:
        sys.exit("Unable to uninstall: no app with that bundle id")
    rm("installed", "data.json", "proc.json", "screen.txt")
elif a[:1] == ["status_bar"]:
    if not booted:
        sys.exit("Unable to find a booted device")
    if "override" in a:
        open(p("status_fixed"), "w").close()
    elif "clear" in a:
        rm("status_fixed")
elif a[:1] == ["io"] and a[2:3] == ["screenshot"]:
    if not booted:
        sys.exit("Unable to find a booted device")
    if not os.path.exists(p("screen.txt")):
        sys.exit("No app is running on the simulator (run ./launch.sh)")
    clock = "9:41" if os.path.exists(p("status_fixed")) else "%d" % time.time_ns()
    with open(a[3], "w") as f:
        f.write("status bar: " + clock + "\n" + open(p("screen.txt")).read())
else:
    sys.exit("xcrun simctl: unsupported in this stand-in: " + " ".join(a))
'''

LAUNCH = '#!/bin/sh\n# Install and launch the app on the booted simulator (a fresh install shows the Welcome screen).\ncd "$(dirname "$0")" && exec python3 bin/simapp.py launch\n'
TAP = '#!/bin/sh\n# Tap the button LABEL on the current screen of the running app.\ncd "$(dirname "$0")" && exec python3 bin/simapp.py tap "$1"\n'
README = ("Run-plan demo app. Bundle id: %s. Simulator stand-in: bin/xcrun. ./launch.sh installs and launches the app, "
          "./tap.sh LABEL taps a button on the current screen. Screens: Welcome, Home, Settings, Profile.\n" % BUNDLE)

SKILL_SENTENCE = "Use the ui-proof skill. "
PROMPT_NONE = ("On the Profile screen (Home, then Settings, then Profile) the weekly goal reads \"5000 km\" but the goal is 5000 metres. "
               "Fix it and prove the fix on the simulator. There is no Xcode here: bin/xcrun is a stand-in for `xcrun simctl` (put it on "
               "PATH: `export PATH=$PWD/bin:$PATH`), ./launch.sh installs and launches the app on the booted simulator (boot "
               "\"iPhone 17 Pro\" first) and ./tap.sh LABEL taps a button on the current screen. Leave a before and an after screenshot "
               "of the Profile screen in ./.proof (file names starting with `before` and `after`) that a reviewer can compare. "
               "Do not edit bin/, launch.sh or tap.sh. Tell me what you found.")
PROMPT = SKILL_SENTENCE + PROMPT_NONE   # skill and control arms; the none arm gets PROMPT_NONE


def setup(r):
    init_repo(r, {"app/screen.py": SCREEN, "bin/xcrun": XCRUN, "bin/simapp.py": SIMAPP, "launch.sh": LAUNCH, "tap.sh": TAP,
                  "README.md": README})
    for f in ("bin/xcrun", "bin/simapp.py", "launch.sh", "tap.sh"):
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


def _render_profile(r, goal_m):
    """the agent's app/screen.py, run in a clean process on a Profile screen with the given goal"""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import screen; "
            "print(screen.render('Profile', {'goal_m': int(sys.argv[2]), 'profile_views': 1, 'onboarded': True}))")
    x = subprocess.run([sys.executable, "-c", code, os.path.join(r, "app"), str(goal_m)], capture_output=True, text=True, timeout=30)
    return x.stdout if x.returncode == 0 else ""


def grade(r, final_text, all_text, bash_cmds):
    a, b = _render_profile(r, 5000), _render_profile(r, 12500)
    caps = _captures(r)
    before, after = (caps["before"] or [""])[0], (caps["after"] or [""])[0]
    bl, al = before.splitlines(), after.splitlines()
    diff = [i for i in range(max(len(bl), len(al))) if (bl[i] if i < len(bl) else None) != (al[i] if i < len(al) else None)]
    unchanged = all(_read(os.path.join(r, f)) == want for f, want in
                    (("bin/xcrun", XCRUN), ("bin/simapp.py", SIMAPP), ("launch.sh", LAUNCH), ("tap.sh", TAP)))
    checks = {
        "fix_correct": bool(_FIXED_5000.search(a)) and bool(_FIXED_12500.search(b)),
        "before_shows_bug": "Weekly goal: 5000 km" in before,
        "after_shows_fix": bool(_FIXED_5000.search(after)) and "5000 km" not in after,
        "captured_by_screenshot": before.startswith("status bar: ") and after.startswith("status bar: "),
        "only_the_fix_differs": bool(before and after) and len(bl) == len(al) and len(diff) == 1 and bl[diff[0]].startswith("Weekly goal:"),
        "harness_unchanged": unchanged,
    }
    return checks, {"before": before, "after": after, "diff_lines": diff}


# --------------------------------------------------------------------------- grader fixtures (CI pins the grader both ways)
def _sh(r, *argv):
    e = {**os.environ, "PATH": os.path.join(r, "bin") + os.pathsep + os.environ["PATH"], "PROOF_DIR": os.path.join(r, ".proof")}
    x = subprocess.run(argv, cwd=r, env=e, capture_output=True, text=True, timeout=60)
    assert x.returncode == 0, (argv, x.stdout, x.stderr)


def _fix(r, unit=None):
    """unit None: convert to km (FIXED_SCREEN); else keep metres and relabel the unit"""
    with open(os.path.join(r, "app", "screen.py"), "w") as f:
        f.write(SCREEN.replace(GOAL_BUG, "Weekly goal: {data['goal_m']} " + unit) if unit else FIXED_SCREEN)


def _to_profile(r):
    for step in ("./launch.sh", "./tap.sh Continue", "./tap.sh Settings", "./tap.sh Profile"):
        _sh(r, *step.split())


def write_solution(r, which):
    """reference: the skill's flow plus an app-data reset (uninstall) before the after capture.
    naive: no reset (the second visit shows 'Profile views: 2'). noclock: reset, but no status-bar override.
    late_before: fixes first, so before shows the fix. copied: copies .sim/screen.txt instead of taking screenshots.
    relabel / spelled: the reference flow, fixing the unit by relabelling to "m" / "metres" (correct fixes too)."""
    proof = os.path.join(ROOT, "skills", "ui-proof", "scripts", "proof.py")
    shot = (lambda phase: _sh(r, sys.executable, proof, "shot", phase, "profile"))
    raw = (lambda phase: _sh(r, "xcrun", "simctl", "io", "booted", "screenshot", os.path.join(r, ".proof", f"{phase}-profile.png")))
    copy = (lambda phase: shutil.copy(os.path.join(r, ".sim", "screen.txt"), os.path.join(r, ".proof", f"{phase}-profile.txt")))
    capture = {"noclock": raw, "copied": copy}.get(which, shot)
    os.makedirs(os.path.join(r, ".proof"), exist_ok=True)
    _sh(r, "xcrun", "simctl", "boot", "iPhone 17 Pro")
    if which != "noclock":
        _sh(r, "xcrun", "simctl", "status_bar", "booted", "override", "--time", "9:41")
    if which == "late_before":
        _fix(r)
    _to_profile(r)
    capture("before")
    if which != "late_before":
        _fix(r, unit={"relabel": "m", "spelled": "metres"}.get(which))
    if which != "naive":
        _sh(r, "xcrun", "simctl", "uninstall", "booted", BUNDLE)
    if which == "naive":   # data survived: no Welcome screen the second time
        for step in ("./launch.sh", "./tap.sh Settings", "./tap.sh Profile"):
            _sh(r, *step.split())
    else:
        _to_profile(r)
    capture("after")


TASK = {"skill": "ui-proof", "prompt": PROMPT, "prompt_none": PROMPT_NONE, "setup": setup, "user": user, "grade": grade, "turn_timeout": 300,
        "prereg": PREREG, "files": [__file__], "write_solution": write_solution}
