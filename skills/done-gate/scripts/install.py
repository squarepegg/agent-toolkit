#!/usr/bin/env python3
"""Register the done-gate hooks (Stop, PostToolUse) in a Claude Code settings file. Idempotent: replaces earlier done_gate.py entries, keeps all others.
  install.py [--settings PATH] [--config PATH] [--state PATH] [--uninstall]
--settings  default ./.claude/settings.json (use ~/.claude/settings.json for every project).
--config    baked into the hook command as DONE_GATE_CONFIG (otherwise done_gate.py's lookup order applies). --state likewise as DONE_GATE_STATE."""
import json, os, shlex, sys
GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "done_gate.py")

def wanted(config=None, state=None):
    env = "".join(f"{k}={shlex.quote(os.path.abspath(v))} " for k, v in (("DONE_GATE_CONFIG", config), ("DONE_GATE_STATE", state)) if v)
    cmd = lambda mode: f"{env}python3 {shlex.quote(GATE)} {mode}"
    return {"Stop": {"hooks": [{"type": "command", "command": cmd("stop"), "timeout": 600}]},
            "PostToolUse": {"matcher": "Edit|Write|MultiEdit", "hooks": [{"type": "command", "command": cmd("edit"), "timeout": 90}]}}

def apply(settings, config=None, state=None, uninstall=False):
    hooks = settings.setdefault("hooks", {})
    for event in ("Stop", "PostToolUse"):
        groups = [g for g in hooks.get(event, []) if not any("done_gate.py" in h.get("command", "") for h in g.get("hooks", []))]
        if not uninstall: groups.append(wanted(config, state)[event])
        if groups: hooks[event] = groups
        else: hooks.pop(event, None)
    return settings

def main(argv):
    opt = lambda n: argv[argv.index(n) + 1] if n in argv else None
    path = opt("--settings") or os.path.join(os.getcwd(), ".claude", "settings.json")
    try: settings = json.load(open(path))
    except FileNotFoundError: settings = {}
    apply(settings, opt("--config"), opt("--state"), "--uninstall" in argv)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh: json.dump(settings, fh, indent=2); fh.write("\n")
    print(f"done-gate hooks {'removed from' if '--uninstall' in argv else 'installed in'} {path}")

if __name__ == "__main__":
    main(sys.argv[1:])
