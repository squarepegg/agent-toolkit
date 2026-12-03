# Deletion test: `payments-database`

| | |
|---|---|
| Repo | `example-service` @ `main` |
| Target | `payments-database/` (5 files, 243 LOC), plus its callers in `payments-workflow` and `payments-api-service` |
| Date | 2026-10-14 |
| Skill | `deletion-test` |
| Inputs | `module_facts.py`, read of all 5 main files, `V001__dunning.sql`, `InvoiceStateStoreTest`, `RecordPayment.kt`, `DunningFilter.kt`, `RecordPaymentTest`, PRD v4 |

## Verdict

**Grain too fine.** `payments-database` is a thin persistence adapter over Postgres. Deleting it is a mild
inconvenience: one real-database test suite would judge a regenerated version. The concept it
serves, *dunning*, is spread across four modules: state and filter in `shared`, update rules
in `workflow`, storage here, and reads in `api-service`. Deleting that concept would be close to
existential: no single place states its invariants, and part of it is unbuilt
(`refundedInPeriod` is never incremented).

## Findings

| dimension | score | evidence | what would raise it |
|---|---|---|---|
| comprehension | 3 | 243 LOC, 8 declarations. KDoc explains the non-obvious parts: prepared statements reused per connection (`PgStoreReader.kt:12-17`), `lazy` so a missing table does not disable the reader, IO-pool confinement (`InvoiceStateWriter.kt:24-28`) | none |
| isolation | 2 | the module needs a real database (`InvoiceStateStoreTest:27`, `postgres:16`). Reads go through the `InvoiceStateReader` interface (2 main impls), but the writer is a concrete class, so `RecordPayment.record` cannot run without the database | an `InvoiceStateWriter` interface beside `InvoiceStateReader` in `shared` |
| mutation ownership | 2 | one writer, `InvoiceStateWriter.upsert` (`:17`), called only from `RecordPayment.kt:51`. The workflow engine keys the virtual object by `customerId-invoiceId` (`WorkflowClient.kt:47`), which serialises writes per row. But the write *rules* (`computeNewState`) live in `workflow`. This module stores; something else decides | none at this grain. At the dunning grain this would be a 3 |
| contract | 2 | the schema is `V001__dunning.sql`; `InvoiceStateStoreTest` round-trips every column, including null timestamps. Versioning is fragile: `applyMigrations` loads that one file by name (`Store.kt:26`), so a `V002__*.sql` would be silently skipped | load every migration in order; test that each is applied |

Deletion dread: **mild inconvenience** for this module, **high** for the dunning concept.
The cause: invariants are implied by `computeNewState` example tests and `DunningFilter`,
and are not stated anywhere as properties.

## What would we rely on to judge a regenerated version?

| tier | oracle | judges |
|---|---|---|
| durable | `InvoiceStateStoreTest` (5 cases, real database: empty read, write→read, subset read, overwrite, null timestamps) | storage round-trip. Survives a rewrite: yes, it is a SQL round-trip |
| durable | `DunningIntegrationTest` (api-service, Testcontainers) | end-to-end dunning via `/charge`. Heavy |
| durable candidate | `RecordPaymentTest` (9 example cases on `computeNewState`) | update rules, as examples only |
| live | metrics `payments.dunning.read_error`, `payments.dunning.record_failed` (`PaymentMetrics.kt:148,152`) | failures only. **No monitor found in repo** |
| missing | invariants of the dunning state machine; the migration set; the single-writer rule; who writes `refundedInPeriod` | |

Today a regenerated `payments-database` would be judged correctly. A regenerated dunning
concept would be judged by 9 examples and one heavy integration suite.

## Three highest-leverage fixes

1. **State the dunning invariants as properties** over `computeNewState` and `DunningFilter`:
   lifetime attempt count never decreases; period counters reset if and only if the period expired;
   every cap check is monotone in its counter. This raises the oracle for the whole concept
   without the database. → `eval-tiering` on `payments-workflow` and `payments-shared/.../invoice`.
2. **Make the migration set a contract:** apply every `migrations/V*.sql` in order, plus a test
   that the applied set equals the files on the classpath. Raises *contract* to 3.
   → `eval-tiering` (test) plus a small code change, on confirmation.
3. **Make ownership explicit:** an ArchUnit rule that only `payments-workflow` depends on
   `InvoiceStateWriter`, and a decision record for who will write `refundedInPeriod`.
   Refund recording is a PRD stretch goal (PRD v4:9, :73), so `isAtRefundCapPerPeriod`
   (`DunningFilter.kt:68`) can never trip today. → `architecture-constraints`, `decision-capture`.

## Proposed files

None. Fixes 1–3 are drafted by the skills named.

## Unknowns

| Unknown | Settles it | Who |
|---|---|---|
| Whether anything outside this repo writes the `dunning` table | the database audit or grants on the schema; other repos | Data platform |
| Whether the refund cap is meant to be live | PRD owner | Payments PM |
| Whether monitors exist for the two dunning metrics | the monitor list | Payments on-call |

## Limitations of this run

- `docs/` is gitignored in this repo (project notes). Citations to `docs/...` (TDD, plan, ADRs)
  resolve only on the author's machine.
- Only this repo was checked for other writers.
- `module_facts.py` matched `Postgres` (a short object name) in prose. Test counts were filtered to
  files that import the package.
- Dread is the model's rating. The team's may differ.

## Next

Run `eval-tiering` on `payments-workflow/src/test` and `payments-shared/src/test/.../invoice`
to draft fix 1.
