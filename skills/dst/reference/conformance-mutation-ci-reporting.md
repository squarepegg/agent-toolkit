# DST steps 8-11: conformance, mutation checks, CI wiring, reporting

Moved out of SKILL.md. Read when you write a conformance test, mutation-check a property, wire CI, or report a finding. The Hard rules in SKILL.md still apply.

## 8. Conformance: required for every hand-written model

Generate ops **up front** from the seed, as a `List<Op>` that doesn't depend on state. Interpret them in **one**
interpreter, and replay the same list against the real dependency (`templates/kotlin/SkeletonConformanceTest.kt`):

- **Choose the sample by coverage, not taste.** `greedyCoverSeeds(candidates, catalog, mustReach)` runs the model and
  picks seeds until every `sometimes`, and each op × answer class, is reached. Pin the result (aim for 5–10 seeds ×
  20–40 ops), add every seed that ever failed, and add a smoke test that the pinned sample still covers (the
  skeleton has one). A hand-picked `1, 2, 3, 7, 42` missed every offset rejection in the durable-execution dry run, so a
  model drift passed conformance.
- Run them on real infrastructure (Testcontainers, `@RestateTest` pinned to the repo's image), and tag the test as
  the repo tags Docker tests. A narrower conformance op mix keeps the full ID catalog as `declaredSometimesIds`, and
  passes the subset it can reach as `requiredSometimesIds`.
- **Real stacks fail differently:**
  - give **every real op a timeout**: a runtime that retries a failing call forever hangs the whole class until
    `@Timeout` (this happened in the dry run: 10 minutes);
  - **never assert inside callbacks the runtime runs** (journaled blocks, retried handlers): the runtime catches and
    retries, and the failure vanishes. Record it, then assert after the op.
- Compare normalized per-op results and the end state. On divergence, fail with the seed, the op index and a diff. A
  divergence is a finding: either the model is wrong, or reality does something the model never considered.
- Where the real stack serializes something the model interleaves, restrict conformance to orderings both can express,
  or gate the real stack deterministically. **List what stays model-only** in the suite README.
- Prove the conformance test detects drift: change the model one rule at a time **in ways only the diff can see**,
  such as an output label or a value no model invariant checks, and watch the diff fail. A drift that trips the
  model's own invariants first proves nothing about conformance. Also break the **production** code once, and show
  that conformance (not the smoke sweep) catches it.

## 9. Mutation-check every property

For each `always` and each oracle, break the SUT or the model in the way the property is meant to catch, run the
sweep, confirm the **intended** ID fails, then restore. For `sometimes`: show once per suite that removing an op trips
the vacuity gate, and individually check each `sometimes` that guards a conditional `always`. Record each break and
the ID that caught it in the PR. Keep the important ones as `mutant catch` tests with test-local faulty variants, not
production flags.

If a stronger check fires first (a step-level oracle, a real contract class), the intended one is **shadowed**.
Either record "shadowed by X", or rerun with X disabled to show the intended one also sees the fault. An invariant
that is always shadowed is redundant, unless it names a formal invariant. A break that **survives** is a coverage gap:
report it. For example, no property checked the backoff schedule.

Also break the harness: a draw from `Random.Default` must trip the replay check. The skeleton and engine were checked
this way (template README, `SimulationEngineSelfTest`).

## 10. CI wiring

| Tier | Seeds | Budget | Contents |
|---|---|---|---|
| PR (smoke, no Docker) | 150 per suite, plus `corpusSeeds` | about 5 s per suite; the whole sim tier in seconds (one engine: 4 classes, about 2.3 s) | sweeps, scenario tests, mutant catches, known-bug pins |
| nightly / manual | 2,000–10,000+, chunked | minutes | the same suites, run through `scripts/seed-sweep.sh` |
| real-infra (Docker) | 5–10 sampled seeds | under 10 min | conformance tests |

- The Gradle test JVM must receive `sim.*` properties, and `SIM_*` must be **task inputs**. Otherwise a repro run is
  UP-TO-DATE and silently does nothing. Copy the snippet in `templates/kotlin/README.md`.
- A class-level `@Timeout` caps long sweeps, so chunk them. Tests that expect the default seed set must pin the
  explicit seed parameters, or an exported `SIM_SEEDS` leaks into them.
- **A failing seed in CI:** copy the seed from the failure into the issue, reproduce it locally with `SIM_SEED`, add
  the seed to `corpusSeeds`, and either fix the bug or pin it as a known bug in the same PR.

## 11. Reporting findings

For each finding, give:
- a **minimal repro**: a deterministic scenario test of a few ops, plus the seed;
- the **invariant** violated, with its formal name;
- **prod reachability**: does production's environment allow it? Consider clock source, real concurrency, deployment
  config (is the feature even on?), and whether every op is an operation production can perform;
- **severity**: what breaks, for whom, and how often;
- **found by**: sweep, scenario, formal model, review or mutant. Be honest; it shapes where effort goes.

Two examples:
- A bug catch needed a backward observation-clock step that `System::nanoTime` can't produce, so it was latent and
  model-only for now.
- A repro first used an illegal direct table write (a review caught it); it was rewritten with legal calls only.

