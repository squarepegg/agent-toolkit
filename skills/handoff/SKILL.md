---
name: handoff
description: Use when a Pi or omp session has grown large or the user is stopping, to write a handoff doc while the prompt cache is warm so a fresh session can continue cheaply. Installs an extension for Pi and omp that (1) appends a handoff request when the user says "stopping"/"signing off", (2) after context first passes a token threshold waits for the current task to finish and then tells the user to run /handoff, (3) provides /handoff [goal]. Not for compaction (lossy, same session) and not a cache keep-alive (both harnesses already warm the cache themselves).
---

# handoff

Every turn re-reads the whole context at the cache-read price, so a 190K-token session costs on each turn what a 5K handoff doc costs once. The doc is requested **as a turn in the live session**, which reads the warm cache (~10% of input price). A side call with a fresh session id or `cacheRetention: "none"` (as Pi's example `handoff.ts` does) would re-pay the whole context at the write price.

| Trigger | Behaviour |
|---|---|
| You type `stopping`, `signing off`, `done for today`, `wrapping up`, `calling it` (whole message) | The handoff instruction is appended to that same message. |
| Context first passes `HANDOFF_TOKENS` (default 120000) | Nothing mid-task. When the agent finishes, a one-time notice: run `/handoff`. |
| `/handoff [goal of next session]` | Sends the instruction; the doc goes to `$HANDOFF_DIR` (default `~/.handoffs/<project>/<timestamp>.md`). |

Once per session: after any trigger fires (or `/handoff` runs) it never prompts again.

## Install

```sh
python3 skills/handoff/scripts/install.py --harness pi    # ~/.pi/agent/extensions/handoff.ts
python3 skills/handoff/scripts/install.py --harness omp   # ~/.omp/agent/extensions/handoff.ts
# restart the harness; add --uninstall to remove
```

## Resume

Start a new session and say: `Read <path> and continue from "Next steps".`

## Layout and tests

- `scripts/handoff_core.ts`: pure policy (stop phrases, threshold state machine, path, instruction). Tests: `node --test skills/handoff/tests/handoff_core.test.ts` (Node 22.6+).
- `scripts/pi_extension.ts`, `scripts/omp_extension.ts`: thin adapters (Pi returns `{action:"transform",text}` from `input`; omp returns `{text}` and does not re-emit `input` for `sendUserMessage`).
- Adapters are not covered by automated tests: they were not run against a live Pi or omp session when written; check with `/handoff` after installing.

## Limits

- Only the whole-message stop phrases trigger; "stopping now, thanks" does not.
- `ctx.getContextUsage()` can be null right after compaction or a model switch; null never triggers.
- The doc is written by the model from its own context: lossy and unverified. Read it before relying on it.
