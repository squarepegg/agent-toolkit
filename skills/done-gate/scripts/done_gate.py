"""Evidence gates for Claude Code (hook protocol: JSON on stdin). Self-contained: needs only python3 + pyyaml + git.
  done_gate.py stop   Stop hook: when the working tree has changes not yet proven, run the repo's `checks`. Any non-zero exit blocks the stop
                      with the output tail; the agent keeps working. After `max_blocks` blocks in a session the gate stands down and says so.
  done_gate.py edit   PostToolUse hook (Edit|Write|MultiEdit): run the repo's `lint` command whose glob matches the edited file; non-zero exit
                      feeds the output back to the agent. `{file}` in a cmd is the absolute path.
  done_gate.py omp-edit / omp-stop   the same two gates for extension hosts (omp: scripts/omp_extension.ts, Pi: scripts/pi_extension.ts): one JSON event in, JSON out for the extension to map. omp sessions often run
                      from a directory that is not a repo, so omp-edit records each repo an edit lands in and omp-stop gates every recorded repo plus the cwd.
                      omp drops the answer of a stop handler that takes over ~30s (the gate would fail open, silently), so the extension passes `wait_s`: omp-stop then runs the
                      checks in a detached worker keyed by the tree hash and waits that long; a slower gate blocks with "still running", the next stop collects the answer.
Entry keys: checks, lint, ignore (globs excluded from the tree hash: scratch/generated files), mode (enforce|advisory), max_blocks, timeout.
advisory = run and report, never block. Stops early (loudly) when the same checks fail on an unchanged tree in 3 evaluations in a row.
The verdict is the exit code, never the agent's prose. Repos without an entry, clean trees and already-proven trees are silent no-ops.
Config (trusted, outside the repo): $DONE_GATE_CONFIG, else $BRAIN_DIR/gates.yaml, else ~/.config/done-gate/gates.yaml; entries keyed by git-toplevel
directory name under `repos:`. A repo's own `.done-gate.yaml` (same entry shape, no `repos:`) is used ONLY if the repo name is in the global `trusted:` list,
because its commands run on every stop. State (per-session pass/block counters): $DONE_GATE_STATE, else $BRAIN_DIR/.cache, else the temp dir."""
import fnmatch, hashlib, json, os, re, signal, subprocess, sys, tempfile, time
import yaml
TAIL = 40
DEFAULT_BLOCKS, DEFAULT_TIMEOUT, LINT_TIMEOUT, STUCK_REPEATS = 3, 300, 60, 2
STOP_POLL, STOP_RUN_START_S, STOP_RUN_MAX_S, STOP_RUN_KEEP_DAYS = 0.2, 10, 3600, 1

def _yaml(path):
    try:
        with open(path) as fh: v = yaml.safe_load(fh)
        return v if isinstance(v, dict) else {}
    except Exception: return {}

def config_path():
    for p in (os.environ.get("DONE_GATE_CONFIG"), os.environ.get("BRAIN_DIR") and os.path.join(os.environ["BRAIN_DIR"], "gates.yaml"),
              os.path.expanduser("~/.config/done-gate/gates.yaml")):
        if p and os.path.exists(p): return p
    return None

def state_dir():
    if os.environ.get("DONE_GATE_STATE"): return os.environ["DONE_GATE_STATE"]
    if os.environ.get("BRAIN_DIR"): return os.path.join(os.environ["BRAIN_DIR"], ".cache")
    return os.path.join(tempfile.gettempdir(), "done-gate")

def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None

def toplevel(cwd):
    out = git(cwd, "rev-parse", "--show-toplevel") if cwd and os.path.isdir(cwd) else None
    return out.strip() if out else None

def ignored(path, patterns): return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(os.path.basename(path), g) for g in patterns or [])

def changed_paths(root):
    """Paths that differ from HEAD (tracked, deleted, untracked) as (status, path); renames report the new path."""
    out = git(root, "status", "--porcelain", "-uall", "-z")
    if not out: return []
    toks, res, i = out.split("\0"), [], 0
    while i < len(toks) and toks[i]:
        st, path = toks[i][:2], toks[i][3:]
        res.append((st, path)); i += 2 if st[0] in "RC" else 1
    return res

def fingerprint(root, ignore=None):
    """Hash of the status and content of every changed, non-ignored path. None when nothing relevant differs from HEAD."""
    h, n = hashlib.sha256(), 0
    for st, path in sorted(changed_paths(root), key=lambda x: x[1]):
        if ignored(path, ignore): continue
        n += 1; h.update(f"{st}\0{path}\0".encode())
        try:
            with open(os.path.join(root, path), "rb") as fh: h.update(fh.read())
        except OSError: h.update(b"<absent>")
    return h.hexdigest() if n else None

def run(cmd, cwd, timeout):
    """(ok, output). A timeout or a missing binary is a failure, never a pass."""
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, ((r.stdout or "") + (r.stderr or "")), r.returncode
    except subprocess.TimeoutExpired: return False, f"timed out after {timeout}s", "timeout"
    except OSError as e: return False, str(e), "error"

def tail(text): return "\n".join(text.strip().splitlines()[-TAIL:])

def state_path(payload):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", str(payload.get("session_id") or "")) or "unknown"
    return os.path.join(state_dir(), f"gate-{sid}.json")

def load_state(path):
    try:
        with open(path) as fh: return json.load(fh)
    except Exception: return {}

def save_state(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh: json.dump(state, fh)

def repo_entry(payload):
    root = toplevel(payload.get("cwd") or os.getcwd())
    if not root: return None, None, {}
    name, cfg = os.path.basename(root), _yaml(config_path()) if config_path() else {}
    entry = (cfg.get("repos") or {}).get(name)
    if name in (cfg.get("trusted") or []):
        local = _yaml(os.path.join(root, ".done-gate.yaml"))
        if local: entry = local
    return root, (entry or None), cfg

def setting(entry, cfg, key, default): return entry.get(key, cfg.get(key, default))

def stop(payload):
    root, entry, cfg = repo_entry(payload)
    if not entry or not entry.get("checks"): return None
    fp = fingerprint(root, entry.get("ignore", cfg.get("ignore")))
    if fp is None: return None
    sp = state_path(payload); st = load_state(sp)
    if st.get("passed") == fp: return None
    timeout = int(setting(entry, cfg, "timeout", DEFAULT_TIMEOUT))
    failed, failures = [], []
    for c in entry["checks"]:
        ok, out, code = run(c["cmd"], root, timeout)
        if not ok:
            name = c.get("name") or " ".join(c["cmd"]); failed.append(name)
            failures.append(f"### {name} (exit {code})\n{tail(out)}")
    if not failures:
        save_state(sp, {"passed": fp}); return None                                      # a pass resets the block and no-progress counters
    body = "\n\n".join(failures)
    if setting(entry, cfg, "mode", "enforce") == "advisory":
        return {"systemMessage": f"done-gate (advisory, not blocking): checks FAIL, work is NOT verified.\n\n{body}"}
    sig = "|".join(sorted(failed))
    repeats = int(st.get("repeats", 0)) + 1 if (st.get("sig"), st.get("fp")) == (sig, fp) else 0
    limit, blocks = int(setting(entry, cfg, "max_blocks", DEFAULT_BLOCKS)), int(st.get("blocks", 0))
    st.update(sig=sig, fp=fp, repeats=repeats); st.pop("passed", None)
    if repeats >= STUCK_REPEATS:
        save_state(sp, st)
        return {"systemMessage": f"done-gate: standing down, no progress: the same checks ({', '.join(sorted(failed))}) failed on an unchanged tree {repeats + 1} times; work is NOT verified. Report the blocker to the user.\n\n{body}"}
    if blocks >= limit:
        save_state(sp, st)
        return {"systemMessage": f"done-gate: standing down after {blocks} blocks; checks still FAIL, work is NOT verified.\n\n{body}"}
    st["blocks"] = blocks + 1; save_state(sp, st)
    return {"decision": "block", "reason": f"done-gate: checks failed ({blocks + 1}/{limit}). Fix the cause, do not claim done until they pass.\n\n{body}"}

def edit(payload):
    root, entry, cfg = repo_entry(payload)
    f = (payload.get("tool_input") or {}).get("file_path")
    if not entry or not entry.get("lint") or not f: return None
    f = os.path.realpath(f)
    if not f.startswith(os.path.realpath(root) + os.sep): return None
    if not os.path.exists(f): return None
    for rule in entry["lint"]:
        if not fnmatch.fnmatch(os.path.basename(f), rule["glob"]): continue
        ok, out, code = run([a.replace("{file}", f) for a in rule["cmd"]], root, LINT_TIMEOUT)
        if ok: continue
        msg = f"lint failed on {os.path.relpath(f, root)} (exit {code}):\n{tail(out)}"
        if setting(entry, cfg, "mode", "enforce") == "advisory": return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "done-gate (advisory): " + msg}}
        return {"decision": "block", "reason": msg}
    return None

OMP_TOOLS, TOUCHED_KEEP_DAYS = ("edit", "write", "ast_edit"), 7
HASHLINE_HEADER = re.compile(r"^\[([^\]\n]+?)(?:#[0-9A-Fa-f]{4})?\]\s*$", re.M)

def omp_paths(payload):
    """Absolute paths an omp edit/write/ast_edit call names: `path`, `paths`, or the [path#TAG] headers of a hashline edit; relative ones against the session cwd."""
    inp = payload.get("input") or {}
    if payload.get("tool_name") not in OMP_TOOLS or not isinstance(inp, dict): return []
    raw = [inp.get("path"), *(inp.get("paths") or []), *HASHLINE_HEADER.findall(inp.get("input") if isinstance(inp.get("input"), str) else "")]
    cwd = payload.get("cwd") or os.getcwd(); out = []
    for p in raw:
        if isinstance(p, str) and p:
            p = os.path.normpath(os.path.join(cwd, os.path.expanduser(p)))
            if p not in out: out.append(p)
    return out

def touched_file(payload):
    pid = re.sub(r"[^0-9]", "", str(payload.get("host_pid") or "")) or "unknown"
    return os.path.join(state_dir(), f"touched-{pid}.txt")

def touched_roots(payload):
    try:
        with open(touched_file(payload)) as fh: return list(dict.fromkeys(l.strip() for l in fh if l.strip()))
    except OSError: return []

def record_touched(payload, root):
    """Remember a repo an omp session edited (per omp process, append-only so concurrent subagents cannot lose each other); drop files of long-dead processes."""
    if root in touched_roots(payload): return
    path = touched_file(payload); os.makedirs(state_dir(), exist_ok=True)
    with open(path, "a") as fh: fh.write(root + "\n")
    old = time.time() - TOUCHED_KEEP_DAYS * 86400
    for n in os.listdir(os.path.dirname(path)):
        f = os.path.join(os.path.dirname(path), n)
        if n.startswith("touched-") and os.path.getmtime(f) < old: os.remove(f)

def nearest_dir(path):
    while path and not os.path.isdir(path) and os.path.dirname(path) != path: path = os.path.dirname(path)
    return path if os.path.isdir(path) else None

def omp_edit(payload):
    """tool_result of an omp edit/write: record the repo, lint each edited file. -> {"additionalContext": text} or None."""
    msgs = []
    for f in omp_paths(payload):
        d = nearest_dir(os.path.dirname(f)); root = toplevel(d) if d else None
        if not root: continue
        record_touched(payload, root)
        out = edit({"cwd": root, "tool_input": {"file_path": f}})
        if out: msgs.append(out.get("reason") or out["hookSpecificOutput"]["additionalContext"])
    return {"additionalContext": "\n\n".join(msgs)} if msgs else None

def first_notice(root, sid):
    """True once per tree and repo session. A stand-down notice costs the agent one extra turn, so the re-stop after it must stay silent (the notice text
    varies between evaluations); a changed tree that still fails is announced again."""
    _, entry, cfg = repo_entry({"cwd": root})
    key = str(fingerprint(root, (entry or {}).get("ignore", cfg.get("ignore"))))
    path = state_path({"session_id": sid}); st = load_state(path)
    if st.get("noted") == key: return False
    st["noted"] = key; save_state(path, st); return True

def stop_roots(payload):
    """The repos an omp/Pi stop gates: the cwd's repo and every repo this process edited."""
    roots = []
    for d in [payload.get("cwd")] + touched_roots(payload):
        r = toplevel(d)
        if r and r not in roots: roots.append(r)
    return roots

def omp_stop_now(payload):
    """Run the stop gate of every `stop_roots` repo to the end, each with its own counters."""
    blocks, notes = [], []
    for r in stop_roots(payload):
        sid = f"{payload.get('session_id') or ''}-{hashlib.sha1(r.encode()).hexdigest()[:8]}"
        out = stop({"session_id": sid, "cwd": r})
        if not out: continue
        if out.get("decision") == "block": blocks.append(out["reason"])
        elif first_notice(r, sid): notes.append(out["systemMessage"])
    if blocks: return {"decision": "block", "reason": "\n\n".join(blocks + notes)}
    if notes: return {"continue": True, "additionalContext": "\n\n".join(notes)}
    return None

def tree_key(payload):
    """(hash, enforcing) of what omp_stop_now would judge: the fingerprint of every gated repo with unproven changes, and whether any of them blocks (not advisory).
    (None, False) when there is nothing to judge."""
    h, n, enforcing = hashlib.sha256(), 0, False
    for r in stop_roots(payload):
        _, entry, cfg = repo_entry({"cwd": r})
        fp = fingerprint(r, entry.get("ignore", cfg.get("ignore"))) if entry and entry.get("checks") else None
        if fp: n, enforcing = n + 1, enforcing or setting(entry, cfg, "mode", "enforce") != "advisory"; h.update(f"{r}\0{fp}\0".encode())
    return (h.hexdigest() if n else None), enforcing

def run_prefix(payload):
    return f"run-{hashlib.sha1(str(payload.get('session_id') or '').encode()).hexdigest()[:12]}-"

def run_path(payload, key):
    return os.path.join(state_dir(), f"{run_prefix(payload)}{key[:16]}.json")

def read_run(path):
    try:
        with open(path) as fh: run = json.load(fh)
        return run if isinstance(run, dict) else None
    except (OSError, ValueError): return None

def write_run(path, run):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh: json.dump(run, fh)
    os.replace(tmp, path)

def run_alive(run):
    pid, age = run.get("pid"), time.time() - run.get("started", 0)
    if age > STOP_RUN_MAX_S: return False
    if not isinstance(pid, int) or pid <= 0: return age < STOP_RUN_START_S      # claimed, the worker has not announced itself yet
    try:
        if os.waitpid(pid, os.WNOHANG)[0]: return False                                 # our own child has exited: reap it (a zombie still answers kill(pid, 0))
    except ChildProcessError: pass                                                       # started by an earlier stop, so init reaps it
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except OSError: pass
    return True

def start_run(payload, key, path):
    """Begin a detached worker for this tree. Runs of this session for other trees are killed first (their answer can no longer be used, and they would still
    spend block budget); files of long-dead runs are pruned."""
    d, mine, old = os.path.dirname(path), run_prefix(payload), time.time() - STOP_RUN_KEEP_DAYS * 86400
    os.makedirs(d, exist_ok=True)
    for n in os.listdir(d):
        f = os.path.join(d, n)
        if not (n.startswith("run-") and n.endswith(".json")) or f == path: continue
        if n.startswith(mine):
            other = read_run(f) or {}
            if run_alive(other) and isinstance(other.get("pid"), int):
                try: os.killpg(other["pid"], signal.SIGTERM)
                except OSError: pass
            os.remove(f)
        elif os.path.getmtime(f) < old: os.remove(f)
    run = {"pid": None, "started": time.time()}
    write_run(path, run)
    job = {"run": path, "payload": {k: v for k, v in payload.items() if k != "wait_s"}}
    child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "omp-stop-run"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    child.stdin.write(json.dumps(job).encode()); child.stdin.close()
    return run

def stop_worker(job):
    """The detached half of a bounded stop: run the gate to the end, then file the answer where the next stop looks for it."""
    path = job["run"]; run = read_run(path) or {"started": time.time()}
    write_run(path, {**run, "pid": os.getpid()})
    try: reply = omp_stop_now(job["payload"])
    except Exception as e: reply = {"continue": True, "additionalContext": f"done-gate crashed ({type(e).__name__}: {e}). Work is NOT verified: say so to the user."}
    write_run(path, {**(read_run(path) or run), "done": True, "reply": reply})

def bounded_stop(payload, wait):
    """omp_stop_now, but never longer than `wait` seconds. The checks run in a detached worker keyed by the tree hash: when they outlast the wait this blocks with
    "still running" (no block budget spent) and the next stop attaches to the same worker and collects its answer. A tree that changed meanwhile starts a new
    run: an answer is never applied to a tree it did not judge. A worker that died without answering is restarted once, then reported as not verified."""
    deadline = time.monotonic() + wait
    key, enforcing = tree_key(payload)
    if key is None: return None
    path, restarts = run_path(payload, key), 0
    run = read_run(path)
    while True:
        if not run or not (run.get("done") or run_alive(run)):
            if restarts: return {"continue": True, "additionalContext": "done-gate: the checks worker died without an answer. Work is NOT verified: say so to the user."}
            run, restarts = start_run(payload, key, path), restarts + 1
        if run.get("done"):
            try: os.remove(path)                                                         # an answer is used once: the next stop judges afresh and counts its own blocks
            except OSError: pass
            return run.get("reply")
        if time.monotonic() >= deadline:
            if not enforcing: return None                                                # advisory never blocks; a later stop on this tree collects the notice
            return {"decision": "block", "reason": f"done-gate: the checks are still running ({int(time.time() - run.get('started', time.time()))}s so far; the host only gives a stop hook a short while, so they continue in the background). "
                    "Work is NOT verified yet. Do not claim done and do not change files (a change restarts them): end your turn now with one short line; the result arrives when you stop again."}
        time.sleep(STOP_POLL); run = read_run(path)

def omp_stop(payload):
    """session_stop / agent_before_settle of an omp or Pi main session: gate the cwd's repo and every repo edited in this process, each with its own counters.
    With a positive `wait_s` the call returns within about that many seconds (see bounded_stop); without it the checks run to the end here (Pi has no handler timeout).
    -> {"decision": "block", "reason"} | {"continue": true, "additionalContext"} (stand-down notice: one extra turn to report it, announced once per failing tree) | None."""
    wait = payload.get("wait_s")
    if isinstance(wait, (int, float)) and not isinstance(wait, bool) and wait > 0: return bounded_stop(payload, wait)
    return omp_stop_now(payload)

def main(argv):
    mode = argv[0] if argv else ""
    try: payload = json.load(sys.stdin)
    except Exception: payload = {}
    fn = {"stop": stop, "edit": edit, "omp-stop": omp_stop, "omp-edit": omp_edit, "omp-stop-run": stop_worker}.get(mode)
    if not fn: print(__doc__); return 2
    out = fn(payload)
    if out: print(json.dumps(out))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
