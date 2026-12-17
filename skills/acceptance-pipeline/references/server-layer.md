# Acceptance scenarios for the server layer (SQL functions and server handlers)

Learned building a contract of about 55 scenarios for a game backed by Postgres functions with row-level security. The
point: the guarantees that matter most (who may read or write what, what is refused, what a retry does) live in SQL and
handlers, not in pure code, and they can be tested against the real migrations with no cloud project and no Docker.

## 1. Triage each scenario by what it needs
| Tier | Needs | Run it |
|---|---|---|
| Pure | the domain functions only | vitest/pytest directly |
| SQL contract | the real migrations in an in-process Postgres | PGlite (Postgres compiled to WASM), see `templates/pglite-db.ts` |
| Handler | the real validator and handler, with `rpc` pointed at the same in-process database | a thin builder that replaces the framework's server-function factory and auth middleware |
| Needs a browser, two connections or a real deployment | something this layer cannot give | tag it, do not fake it |
Decide the tier per scenario before writing tests; mark the ones this layer cannot prove instead of writing a test that passes vacuously.

## 2. The in-process database
- Apply the repo's migrations unchanged, in order. Only fake the platform surface they touch: the API roles, `auth.uid()`, a
  stub `realtime` schema.
- **Grant the API roles the platform's default privileges** (`ALTER DEFAULT PRIVILEGES ... GRANT ALL ... TO anon, authenticated`).
  Without them, the migrations' `REVOKE`s change nothing and every "direct table access is denied" test passes vacuously.
  A mutant that deletes the `REVOKE` caught this.
- Callers are a role plus a user id (`SET ROLE`, `request.jwt.claim.sub`). `rpc(fn, args)` calls a scalar public function.
  Pass SQL arrays explicitly, e.g. `rpc("lookup", { ids }, { ids: "uuid[]" })`; untyped arrays are JSONB.
  For set, table or overloaded functions use `query("SELECT * FROM public.lookup($1::uuid[])", [ids])` and check every row.
  Run each caller's whole sequence (set user, set role, query, reset role) exclusively, through a promise queue: on one shared
  connection, overlapping callers (`Promise.all`) otherwise run a statement under another caller's role, e.g. as BYPASSRLS.
  Give tests an `admin` handle only for arranging state the API cannot reach (back-dating a row), never for assertions.
- One connection: row locks and simultaneous writers cannot be observed. A "second caller at a stale revision" test checks the
  compare-and-swap logic, not a race. Say so in the scenario; add a real-Postgres CI job if the race is the promise.

## 3. What to assert
- A refused operation changes nothing: assert the stored state after the failure, not only the error.
- Ownership: a second account sees and changes only its own rows; there is no owner argument to supply.
- Closed surface: anonymous callers and direct table reads, updates and deletes are refused; internal helpers are not callable.
- Boundaries exactly: the limit passes, one more fails (bytes, counts, lengths, time windows), checked from both sides.
- Privacy: the exact fields of a public view; no user id anywhere in the output.
- Idempotence and replay: a repeated claim pays nothing more; a retry with the same id is a no-op; the same id reused for a
  different payload is refused.

## 4. Handler harness
Replace three things in the test module, keep everything else real: the framework's `createServerFn` with a builder that keeps
the input validator and the handler and drops transport; the auth middleware with "the test names who is signed in"; the
privileged client with one backed by the database's service caller. Database errors come back as `{ error }` like the real
client. Add a hook that runs just before the privileged client's call so a test can land a competing write in the gap and
exercise retry logic. State plainly what is not exercised (the framework's own request pipeline).

## 5. Check the tests with mutants, against the SQL
Break the migrations on purpose, one change at a time (remove a revision check, widen a limit by one, drop a `REVOKE`, drop an
ownership clause, flip a comparison), run the scenarios, restore, record killed or survived. Expect survivors on the first pass:
- A test whose precondition silently fails passes for the wrong reason. Assert the honest case first (a precondition test),
  then assert the specific error message for each forged case.
- A boundary test that overshoots the limit never hits the boundary. Build the payload to exactly N and N+1.
- Two rules rejecting the same input hide each other; the removed rule survives. Aim the input at one rule.
- Equivalent mutants (a lock that only matters with two connections) are listed, not chased.

## 6. Harness helpers must build what they claim
A helper that builds state (a tier-N particle, a finished run) is part of the oracle. Review found three ways one went wrong:
ids that the system's own randomness turns into something else (a rule that "ignites" new dust once a big object exists);
a second call reusing ids the first call already used, so replay skips them silently; and an equality snapshot that omits a
reward-bearing field, so a regression there passes. Choose ids that the rules cannot alter, make ids fresh per call, include every
reward or unlock field in the snapshot, and assert the state a scenario depends on was actually reached (a cycle, a winner).
Also order operations the way the system does: a test whose "late" operation carries an earlier logical counter than the ones it
should follow is replayed in the wrong order and can never fail.

## 7. Ship it as stacked PRs, one per guard mode
`guard.py` allows different file classes per task, so a single branch that adds a dependency, a harness change, scenarios and
docs fails as one PR. Split by class: gate and config (`task:dsl`), dependency and rules text (feature), harness (`task:dsl`),
scenarios (`task:coverage`), docs (feature). Verify each commit with `guard.py --task <mode>` before pushing.
Never apply the approval label yourself; it is the human's sign-off.
