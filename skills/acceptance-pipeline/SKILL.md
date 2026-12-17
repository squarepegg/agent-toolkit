---
name: acceptance-pipeline
description: Use when setting up or running BDD / acceptance-test-driven delivery with coding agents - human-owned scenarios as the contract, an acceptance layer in CI, risk-tiered review of scenario changes, bug-to-scenario feedback, or reviewing Gherkin/scenario quality. Triggers - "BDD with agents", "acceptance tests for the pipeline", "agent keeps editing the tests", "what should CI gate on for agent PRs". Composes spec-first and tests-as-data; does not replace them.
---

# Acceptance pipeline

An agent that writes both the scenarios and the code produces two artifacts that agree with each other, not evidence.
The value of BDD for agents is one thing: **an executable oracle the implementer cannot rewrite**, owned by a human.
Gherkin is optional; the oracle is not. Sources: Farley (ATDD, four-layer DSL), Böckeler (TDD in the agent loop),
Vaccari (tests as data), Duglas (read-only acceptance tests + hook). Pieces below marked [own] are new here.

## Roles (do not collapse them)
| Who | Owns | May change |
|---|---|---|
| Human | scenarios (the contract) | scenarios, with a stated reason |
| Agent | implementation, unit tests, DSL/driver plumbing under supervision | never scenarios in a `feature` task |
| CI | enforcement, tiering, evidence | nothing; it only decides |

## 1. Pick the form
- A non-engineer will read the features, or an external reviewer signs them off -> **Gherkin** + a Cucumber-family runner.
- Otherwise -> `tests-as-data` table or scenario DSL (same given/when/then, no Gherkin tooling).
- Never derive the contract from existing code. Code-derived scenarios (characterization) are only for pinning behaviour
  before a rewrite (`tests-as-data` §4) and must be labelled "current, not intended".

## 2. Write the contract (human-owned)
1. Discovery first: `spec-first` interview. Concrete examples, one rule per example, edge and failure cases named by the human.
2. Formulate: each acceptance criterion becomes one scenario with a stable ID (`R3`, `E2`) cited in its title or tag.
3. Review each scenario against `references/scenario-rules.md` (what, not how; one behaviour; business words; observed at the boundary).
4. Layer the harness (Farley) [shape]: scenario -> domain DSL -> protocol driver (API/UI/CLI) -> system. Scenarios say
   `placeOrder`, never `click button`. Each scenario starts from a running system with no data and shares none.
   The DSL and drivers are plumbing the agent may build, but a human reviews any diff to them (they are part of the oracle).
5. Run the scenarios and **see each red for the right reason** (missing behaviour, not import or fixture error). Commit them
   alone, before any implementation. That commit is the contract.

## 3. Build (agent)
Short prompt: the feature in two sentences, the scenario path, "make `<check command>` pass without editing scenarios".
Rules in the repo instructions file:
- Scenario, DSL and driver paths are read-only in a `feature` task. If a scenario looks wrong, stop and say why; never edit it.
- No special-casing test conditions (test ids, env flags). Grep for it in review.
- One command defines done and the agent pastes its output tail.

## 4. Enforce in CI, not in a prompt [own]
A hook is feedback; CI is the wall. `templates/acceptance.yml` runs three jobs:
1. **contract-guard**: `tests-as-data/scripts/guard.py` against the PR base, task type from a PR label (`task:refactor|coverage|dsl`,
   default `feature`). In `.tests-as-data.json` put scenarios under `scenario`, and DSL/drivers, CI config and the gate's own
   config under `runner`. Then a `feature` PR cannot touch the contract or the gate; adding scenarios needs `task:coverage`,
   changing the DSL/drivers or CI needs `task:dsl`.
2. **risk-tier**: `scripts/risk_gate.py` classifies the diff. In `.acceptance.json` explicitly list the scenario globs under
   `scenarios` and every runner glob (including the workflow, scripts and both configs), auth, payments, migrations and
   permissions under `high_risk`. Unlisted files are low risk. A high-risk diff fails unless an approval flag is passed.
   The template uses the personal repo owner's `contract-approved` label event on the current head and base. Apply it last:
   after any update, remove and reapply it following review. For an organization, replace the owner check with your reviewer policy.
   Rename-safe: the diff lists both the old and new path.
3. **acceptance**: the scenario suite, as its own job with its own name, run against a deployed production-like instance
   when one exists. A red `acceptance` job means the behaviour is wrong; a red `contract-guard`/`risk-tier` job means the
   contract changed. Different jobs, different owners; never "fix" one by editing the other.
Limits: a PR runs its own workflow file, so the wall only holds with branch protection requiring these checks plus CODEOWNERS on
`.github/`, the scripts and the configs. Private repos on a free plan cannot enforce that; there the labels are a speed bump, not a wall.
Also run: requirement-ID trace (`spec-first/scripts/trace.py`), and a mutation run on the changed module (Böckeler's
regression sensor). Mutation shows the tests catch faults; it does not show they are right (`tests-as-data` §7 oracle).

## 5. Close the loop [own]
- Every bug, incident or support case becomes a scenario **first** (red), then the fix. The human writes or approves it.
- When a scenario change is requested by the agent, it is a proposal in the PR (`## Proposed scenario change` + reason),
  merged only through the `high` tier.
- Weekly, list scenarios no one has changed or failed in N months; either they are stable or dead. Decide, do not auto-delete.

## 6. Server layer (SQL, handlers) [own]
Most guarantees that matter live in database functions and handlers. Test them against the repo's real migrations in an in-process
Postgres, and the real handlers on top of it; no cloud project or Docker. Triage each scenario by tier (pure, SQL, handler,
needs-more), tag what this layer cannot prove, and mutate the SQL to check the tests. Recipe, pitfalls and `templates/pglite-db.ts`
are in `references/server-layer.md`.

## 7. When to skip
Spikes and prototypes (learn first, then encode what you learned and rebuild). Pure refactors (spec = "existing scenarios stay
green"; use `--task refactor`). One-line fixes: a single failing regression scenario is the whole ceremony.

## Check it works (do once per repo)
1. Edit a scenario in a branch as an agent would: `contract-guard` and `risk-tier` must go red.
2. Make a deliberately wrong implementation: `acceptance` must go red with a readable failure.
3. Introduce a mutant in the changed module: some scenario or unit test must fail. A surviving mutant means add scenarios.

## Related
`spec-first` (interview, lock, verdict) - `tests-as-data` (formats, guard, goldens, mutation) - `done-gate` (agent completion) -
`adversarial-sdlc` (when the component must survive attack) - `decision-capture` (record why a scenario changed).
Tests: `tests/test_risk_gate.py`.
