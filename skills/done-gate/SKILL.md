---
name: done-gate
description: Make "done" require proof. A Stop hook runs the repo's real checks (typecheck, tests) when the working tree has unproven changes and blocks the stop on any non-zero exit; a PostToolUse hook runs the repo's linter on each edited file and feeds failures back. Verdict is the exit code, never the agent's prose; bounded by a per-session block budget that stands down loudly. Use when adding, configuring, debugging or installing completion gates or per-edit lint for a repo, when a session was blocked by "done-gate:", or when asked to enforce that checks pass before the agent finishes. Not a replacement for reading the output of the checks yourself.
---

# Done gate

Hooks enforce; this skill is the manual. Needs `python3`, `pyyaml`, `git`. Everything lives in this directory (`scripts/done_gate.py`, `scripts/install.py`, `scripts/omp_extension.ts`, `scripts/pi_extension.ts`, `gates.example.yaml`).

## Install (once per settings file)
`python3 <skill>/scripts/install.py [--settings ~/.claude/settings.json] [--config PATH] [--state PATH]`
Default settings file is `./.claude/settings.json`. Re-run to update paths; `--uninstall` removes only done-gate entries. Hooks apply to the next session.

## Install under omp or Pi
omp and Pi ignore the `hooks` key of Claude settings, so the Claude install above gates nothing there. `python3 <skill>/scripts/install.py --harness omp|pi [--config PATH] [--state PATH]` writes `done-gate.ts` into `~/.omp/agent/extensions` or `~/.pi/agent/extensions` (`--extensions-dir` to change it, `--uninstall` to remove it; restart the harness). It maps omp's `session_stop` or Pi's `agent_before_settle`, plus `tool_result` after edit/write, onto the same gate. These sessions often start outside any repo, so the stop gate covers the cwd's repo and every repo this process changed with the edit/write tools; repos changed only through bash are not covered. A stand-down notice is announced once per failing tree. A gate that cannot run (python3 or pyyaml missing, crash, timeout) is reported as NOT verified, never as a pass. All installs can coexist: nothing fires twice.

## Configure a repo
Run `python3 <skill>/scripts/detect.py <repo> [--trial]` to draft an entry from the commands the repo already defines. Priority: scripts named in the repo's `AGENTS.md`/`CLAUDE.md` (a path like scripts/foo.sh; these replace manifest guesses), then package.json scripts, Makefile, go, cargo, swift, pytest/ruff/mypy, then check-named `scripts/*.sh` when the docs name none. It prints the draft on stdout and where each check came from on stderr, and never writes: review, then merge into the config. `--trial` runs each check once (120s cap) and reports pass/fail and seconds, so wrong or slow picks show before they gate you; drop anything over ~60s (simulator, full lint, CI-style scripts) or give it a longer `timeout`. Or copy `gates.example.yaml` by hand. Entries are keyed by the repo's directory name. Config lookup: `$DONE_GATE_CONFIG`, `$BRAIN_DIR/gates.yaml` (if you keep a knowledge-base checkout), `~/.config/done-gate/gates.yaml`.
- `checks`: argv lists run from the repo root at Stop. Use the commands the project already defines (manifest scripts, `make`, CI); never invent new ones.
- `lint`: `{glob, cmd}`; `{file}` is the absolute edited path. Keep it fast (60s cap).
- `ignore`: globs (path or basename) left out of the tree hash, so scratch and generated files neither trigger nor invalidate a pass.
- `mode: advisory`: run and report, never block (lint arrives as context, checks as a message). Use it to trial a new repo, then drop the line to enforce.
- Repo-local `.done-gate.yaml` is read only if the repo is in the global `trusted:` list. Why: its commands run on every stop, so a cloned repo must not be able to add them.

## What the gate does
- Repo not configured, or tree clean, or this exact tree already passed → silent no-op. Chat-only sessions cost nothing.
- Any check fails or times out → the stop is blocked with the last 40 lines of output. Fix the cause; do not report done.
- It stands down with "NOT verified" after `max_blocks` (default 3) blocks in a session, or earlier when the same checks fail on an unchanged tree three evaluations in a row (no progress: the cause is outside the session). Then say so in your reply and name the blocker; never present the work as verified.
- A passing tree is remembered per session by a hash of every changed file's status and content (minus `ignore`); any later edit re-runs the checks. A pass resets the block and no-progress counters.

## When blocked
Read the failing output, fix the root cause, rerun the check yourself. Do not edit `gates.yaml`, loosen a check or add `|| true` to get past the gate unless the user asks.

## Test
`python3 <skill>/tests/test_done_gate.py`, `python3 <skill>/tests/test_detect.py`, then `python3 <skill>/tests/planted_bugs.py` (mutation check: every hand-written mutant in `tests/mutants/*.yaml` must be caught; a survivor means an untested behaviour, so add a test, never delete the mutant). All need `pyyaml`.
