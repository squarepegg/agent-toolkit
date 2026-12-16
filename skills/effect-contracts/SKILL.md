---
name: effect-contracts
description: Use when writing or reviewing an agent tool that changes the outside world (send email, DB write, payment, API mutation, file or infra change), when asked to make an agent's actions retry-safe, auditable or "verify the tool really did it", or when a tool reported success but the state is wrong. Gives each write tool an effect class, idempotency key, precondition, before-snapshot, independent read-back verify and reconcile, then proves it with a fault matrix.
---

# Effect contracts

A write tool's return value is a claim, not evidence: SMTP `250` means "accepted by the next hop", a rowcount says nothing about commit, a timeout says nothing about whether the write landed. A contract checks the world instead.
Skip it for read-only tools and pure functions. Spend it on irreversible or costly writes; a contract costs about 2-4x the tool's lines in the examples measured.

## Per write tool, in this order
1. **Class.** Ask "what happens if I call this twice with the same arguments?" `idempotent`: nothing new, safe to re-execute. `compensable`: an undo exists and you will really write and test it. `irreversible`: anything else. When unsure, irreversible.
2. **Idempotency key** from the intent (request id, order id), never time or random. Put the key into the world (Message-ID, unique column) so a later read can answer "did it happen?".
3. **Name the read-back path before writing verify**: an independent read (fresh DB connection, GET of the resource, IMAP `Sent`, provider API). Never the tool's return value, status code, rowcount or its own connection. No such path: stop, and report which system or permission is missing. A contract cannot be written.
4. **Precondition**: a fresh read that says it is safe to start ("not already sent", "not already refunded"). Runs on first call only; a retry legitimately sees a changed world.
5. **Before snapshot**: the smallest JSON-friendly read taken before the write that lets verify check *only the intended change*. Without it you cannot see collateral damage (a missing `WHERE` updating every row).
6. **Verify**: assert the exact intended post-state, no collateral change, and exactly once. Assertion style: return `None` to pass, raise or return a string saying what differs. "No exception" is not verification.
7. **Reconcile** (irreversible, compensable): from the world alone, return applied, not applied, or unknown. Say not applied only when provable; half-written state is unknown and goes to a human. A timeout is not a failure: the call may still be in flight or queued, so a lookup that finds nothing proves nothing until that window has passed or the remote confirms non-delivery; until then the answer is unknown. After a crash, `applied` lets verify run without re-executing; `not applied` re-executes only after a recorded error, never from a dangling attempt that may still be in flight.
8. **Violation policy**: halt and alert by default. Compensate automatically only when the undo is tested.

## Prove it: the fault matrix
A verify you have never seen fail is not a contract. For each tool:
- Run the same contract over the clean implementation (**no false positives**) and over one variant per fault you claim to catch: reported success but no write, partial write, wrong target, duplicate write, never committed, crash after write, crash before write, collateral rows changed.
- Run the unguarded tool, retrying on exceptions and trusting the return value. If it is not silently wrong on a fault, the contract adds nothing for that fault; say so.
- Expected outcomes: clean passes; each bug halts; crash after write reconciles to applied (no second write); crash before write reconciles to not applied and retries.
- Write the ground truth by hand, separately from verify. It shares your blind spots: the matrix covers only faults you thought of.

## Traps seen in practice
- First-draft verifies give false positives: CRLF vs LF, int dict keys stringified by JSON, a verify that returned `None` read as failure. Run the clean case first.
- Verify detects, it does not prevent. A duplicate write has already happened when verify runs; prevention needs the precondition or a backend-side guard.
- An irreversible effect halts on any tool exception it cannot reconcile: count that availability cost. After a reconcile the original result is lost (`None`).

## Per-node and replicated systems
Find the layer the effect lives in. Per-node commands (config, reload, pause) are not replicated: read back on every node and snapshot unrelated settings, or collateral goes unseen (`RESET ALL` also cleared replication config). For replicated data, read back on the primary: in a local trial it caught every tool bug with no wait. Read a replica only to check a reader's path, polling longer than the measured lag tail: too short falsely halts a correct tool, too long delays every real halt by that long. Measure the lag; do not guess.

## With the `agent-effects` library
```python
rt = Runtime(EventLog("run.db"), world=db, alert=page_oncall)

@rt.effect(cls=EffectClass.IRREVERSIBLE,
           idempotency_key=lambda a: f"credit:{a.request_id}",
           before=lambda a, db: db.snapshot(),
           verify=verify_credit,        # (a, result, world, before)
           reconcile=reconcile_credit)  # (a, world, before) -> APPLIED | NOT_APPLIED | anything else = unknown
def apply_credit(customer_id, amount, request_id): ...
```
Contracts get `a` (the tool's bound arguments as attributes). `precondition(a, world)` and `verify` pass on `True`/`None` and fail on `False`, a string (the message) or an exception. `reconcile` returns `APPLIED`, `NOT_APPLIED`, or anything else (unknown). Worked example: `reference/db_credit.py`. By hand, the same steps wrap any tool; log attempted, executed and verified to an append-only store.

## Hand-offs
Invariants enforced by construction: `correctness-first-design`. Seeded faults at scale: `deterministic-simulation-testing`.
