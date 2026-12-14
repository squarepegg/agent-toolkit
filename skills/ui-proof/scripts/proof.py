#!/usr/bin/env python3
"""Before/after evidence on the iOS Simulator; the verdict is the exit code of `check`.

  proof.py boot [DEVICE_NAME_OR_UDID]      boot (idempotent), fix the status bar, print the UDID
  proof.py shot PHASE NAME                 screenshot -> DIR/PHASE-NAME.png          PHASE = before | after
  proof.py rec PHASE NAME start|stop       video      -> DIR/PHASE-NAME.mov
  proof.py check [--after-only]            exit 0 only if every NAME has both phases, non-empty, after != before
Env: PROOF_DIR (default ./.proof), PROOF_DEVICE (UDID; default: the one `boot NAME` saved in DIR/.device, else "booted")."""
import hashlib, os, signal, subprocess, sys, time

DIR = os.environ.get("PROOF_DIR", ".proof")
PHASES = ("before", "after")
EXTS = (".png", ".mov")
DEVICE_FILE = os.path.join(DIR, ".device")


def _saved_device():
    try:
        return open(DEVICE_FILE).read().strip() or "booted"
    except OSError:
        return "booted"


# `boot NAME` runs in its own process: it saves the UDID so later shot/rec calls hit the same simulator.
DEVICE = os.environ.get("PROOF_DEVICE") or _saved_device()


def simctl(*a, **kw):
    return subprocess.run(["xcrun", "simctl", *a], check=True, text=True, **kw)


def path(phase, name, ext):
    if phase not in PHASES or not name or "/" in name or name.startswith("."):
        sys.exit(f"proof: phase must be before|after and name a plain word, got {phase!r} {name!r}")
    os.makedirs(DIR, exist_ok=True)
    return os.path.join(DIR, f"{phase}-{name}{ext}")


def boot(target):
    if target:
        global DEVICE
        out = simctl("list", "devices", "available", capture_output=True).stdout
        udid = target if target.count("-") == 4 else next(
            (l.split("(")[1].split(")")[0] for l in out.splitlines() if f"{target} (" in l), None)
        if not udid:
            sys.exit(f"proof: no available simulator named {target!r}")
        DEVICE = udid
        r = subprocess.run(["xcrun", "simctl", "boot", udid], capture_output=True, text=True)
        if r.returncode and "current state: Booted" not in r.stderr:
            sys.exit(f"proof: boot failed: {r.stderr.strip()}")
        simctl("bootstatus", udid, "-b", capture_output=True)
        os.makedirs(DIR, exist_ok=True)
        with open(DEVICE_FILE, "w") as f:
            f.write(udid)
    simctl("status_bar", DEVICE, "override", "--time", "9:41", "--batteryState", "charged",
           "--batteryLevel", "100", "--cellularBars", "4", "--wifiBars", "3")
    print(DEVICE)


def rec(phase, name, action):
    out = path(phase, name, ".mov"); pidf = out + ".pid"
    if action == "start":
        if os.path.exists(pidf):
            sys.exit(f"proof: recording already running ({pidf})")
        if os.path.exists(out): os.remove(out)  # a .mov from an earlier run must not satisfy the wait below
        p = subprocess.Popen(["xcrun", "simctl", "io", DEVICE, "recordVideo", "--force", out],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        open(pidf, "w").write(str(p.pid))
        for _ in range(100):  # return only once recording began, so an immediate stop is not lost
            if os.path.exists(out) or p.poll() is not None: break
            time.sleep(0.05)
        if p.poll() is not None:
            os.remove(pidf); sys.exit("proof: recordVideo exited immediately (is a simulator booted?)")
    elif action == "stop":
        if not os.path.exists(pidf):
            sys.exit("proof: no recording running for that phase/name")
        pid = int(open(pidf).read()); os.remove(pidf)
        # Only signal the process if it is still our recorder: the pid may be dead or reused.
        cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
        if "recordVideo" not in cmd or out not in cmd:
            sys.exit(f"proof: the recorder (pid {pid}) is no longer running; {out} may be truncated: capture it again")
        try: os.kill(pid, signal.SIGINT)
        except ProcessLookupError: sys.exit(f"proof: the recorder (pid {pid}) exited before stop; capture {out} again")
        for _ in range(100):  # simctl finalizes the file after SIGINT
            try: os.kill(pid, 0)
            except ProcessLookupError: break
            time.sleep(0.1)
    else:
        sys.exit("proof: rec action must be start|stop")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def check(after_only):
    if not os.path.isdir(DIR):
        sys.exit(f"proof: INCOMPLETE: no evidence directory {DIR}")
    names, running = {}, []
    for fn in sorted(os.listdir(DIR)):
        stem, ext = os.path.splitext(fn)
        if fn.endswith(".pid"): running.append(fn); continue
        if ext not in EXTS or "-" not in stem: continue
        phase, name = stem.split("-", 1)
        if phase in PHASES: names.setdefault((name, ext), {})[phase] = os.path.join(DIR, fn)
    fails = [f"recording still running: {r[:-4]}" for r in running]
    if not names: fails.append("no captures found")
    rows = []
    for (name, ext), ph in sorted(names.items()):
        for phase in PHASES:
            if phase not in ph and not (after_only and phase == "before"):
                fails.append(f"{name}{ext}: missing {phase}")
        for phase, p in ph.items():
            if os.path.getsize(p) == 0: fails.append(f"{os.path.basename(p)}: empty")
            else: rows.append((os.path.basename(p), os.path.getsize(p), sha(p)))
        if len(ph) == 2 and all(os.path.getsize(p) for p in ph.values()):
            if sha(ph["before"]) == sha(ph["after"]):
                fails.append(f"{name}{ext}: after is byte-identical to before (the fix changed nothing visible, or the capture is stale)")
            elif os.stat(ph["after"]).st_mtime_ns < os.stat(ph["before"]).st_mtime_ns:
                fails.append(f"{name}{ext}: after is older than before (a stale capture from an earlier run; recapture after)")
    with open(os.path.join(DIR, "EVIDENCE.md"), "w") as f:
        f.write("# UI proof\n\n| file | bytes | sha256 |\n|---|---|---|\n")
        f.writelines(f"| {a} | {b} | {c[:16]} |\n" for a, b, c in rows)
        f.write("\n" + ("INCOMPLETE:\n" + "".join(f"- {x}\n" for x in fails) if fails else "COMPLETE (a human still looks at the images)\n"))
    if fails:
        sys.exit("proof: INCOMPLETE\n" + "\n".join(f"  - {x}" for x in fails))
    print(f"proof: COMPLETE, {len(rows)} files, see {DIR}/EVIDENCE.md")


def main(argv):
    if not argv: sys.exit(__doc__)
    c, a = argv[0], argv[1:]
    if c == "boot": boot(a[0] if a else None)
    elif c == "shot" and len(a) == 2: simctl("io", DEVICE, "screenshot", path(a[0], a[1], ".png"), capture_output=True)
    elif c == "rec" and len(a) == 3: rec(*a)
    elif c == "check": check("--after-only" in a)
    else: sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
