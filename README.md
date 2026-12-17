# agent-toolkit

Personal collection of agent skills, small utilities and benchmarks.

## Skills

| Path | What |
|---|---|
| `skills/adversarial-sdlc` | Spec → tests → design → build → adversarial attack → deterministic gate. Produces code that survived review and states residual risk. Has its own `README.md` (models, gate, Docker and optional Kubernetes backends), `docs/specs/` and `tests/`. |
| `skills/dst` | Deterministic simulation testing: seeded ops, virtual clock, fault injection, seed sweeps, model-vs-real conformance. Kotlin engine plus a Python sketch. |
| `skills/doubt` | Doubt-driven development: materialize a fresh-context reviewer biased to disprove before a non-trivial decision stands. |
| `skills/evidence-gated` | Evidence-gated decisions: criteria, computed checks, blind screen, deterministic verdict. |
| `skills/correctness-first` | Correctness-first design: before code, write invariants, what is enforced by construction, down vs gray-failure signals; design an invariant-checking workload (ops + skewed inputs + concurrent checker + faults, bank-test template) and hand it to `dst` / `spec-first`. |
| `skills/property-tests` | Property tests from examples: the dumbest implementation that passes your tests, then round-trip / invariant / idempotence / oracle / metamorphic properties. |
| `skills/tests-as-data` | Tests as data for agent-written code: tables, scenario DSLs, golden/approval tests and evals as small human-readable files run by a frozen runner; red-first TDD, determinism rules, and `scripts/guard.py`, which fails a diff that touches test data or the runner in a task that should not. Tests: `tests/test_tests_as_data.py`. |
| `skills/acceptance-pipeline` | BDD/ATDD for agent-driven delivery: a human-owned scenario contract the agent cannot edit, enforced in CI (`contract-guard` via `tests-as-data/scripts/guard.py`, risk-tier gate `scripts/risk_gate.py`, separate `acceptance` job), a Farley-style DSL/driver layering, a server-layer recipe (real migrations in in-process Postgres, handler harness, SQL mutants, one stacked PR per guard mode), and 27 scenario review rules. Composes `spec-first` and `tests-as-data`. Tests: `tests/test_risk_gate.py`. |
| `skills/spec-first` | Interview the user into a checkable spec (code first, one decision at a time, defaults marked assumed), then verify the change with a fresh reviewer that sees only spec + diff + raw output; scripts decide PASS / FAIL / NOT CHECKED. Tests: `tests/test_spec_first.py`, `tests/planted_bugs.py`; live evals: `evals/run_evals.py`. |
| `skills/effect-contracts` | Effect contracts for agent write tools: effect class, idempotency key, precondition, before snapshot, independent read-back verify, reconcile, then a fault matrix that proves it (clean passes, each bug halts, unguarded retry shown silently wrong). Python library `agent-effects` or by hand. |
| `skills/code-review` | Risk-triage a change into tiers T0-T3 with deterministic rules (impact, boundary, detectability, recovery), then two-axis review with a finder/verifier split, evidence-gated findings, union of repeated runs and a pass-count gate. Scripts, planted-defect corpus and a mutation check. |
| `skills/done-gate` | Make "done" require proof in Claude Code, omp and Pi: a Stop hook (the `session_stop` extension event under omp, `agent_before_settle` under Pi) runs the repo's real checks on unproven trees and blocks on any non-zero exit; a PostToolUse hook feeds per-edit lint failures back; bounded block budget, loud stand-down on no progress, advisory mode, ignore globs, trusted-config rule. `detect.py` drafts a repo's checks from AGENTS.md/CLAUDE.md, `scripts/*.sh` and manifests (`--trial` times them); `install.py` registers the hooks (`--harness omp|pi` installs the extension in `scripts/omp_extension.ts` or `scripts/pi_extension.ts`). Tests: `tests/test_done_gate.py`, `tests/test_detect.py`, `tests/omp_extension.test.ts` and `tests/pi_extension.test.ts` (need bun); mutation check: `tests/planted_bugs.py`. |
| `skills/explain-back` | Closed-book explain-back for agent-built work: questions grounded in verbatim quotes, confidence rated before each answer, blind grading scored in code, spaced retrieval, and a `check` that gates a large change in `done-gate`. Harness-agnostic (any stdin-to-stdout model command, or paste). Tests: `tests/test_explain_back.py`. |
| `skills/ai-practice` | How you work with agents, measured: evidence-tiered rubric (every practice has a source, a tier and a verified flag), weekly review of your counts against your own baseline ending in one experiment, learning mode for new concepts, and a predict-then-measure log with a coin flip. Tests: `tests/test_practice.py`. |
| `skills/regen` | Six Phoenix-style skills for mature code: implementation-memory audit, eval tiering, deletion test, architecture constraints, decision capture, compaction pass. Link the ones you use. |
| `skills/ui-proof` | UI proof on the iOS Simulator: before/after screenshots or video of the same screen, and `scripts/proof.py check` (exit code, not prose) decides if the evidence is complete. Tests: `tests/test_ui_proof.py` (fake `xcrun`, no simulator). |

Each skill is a directory with a `SKILL.md`, and optionally `roles/`, `scripts/`, `templates/`,
`reference/` and `examples/`.

### Install

```sh
# pi / Agent Skills hosts
ln -s "$PWD/skills/adversarial-sdlc" ~/.agents/skills/adversarial-sdlc
ln -s "$PWD/skills/dst"               ~/.agents/skills/deterministic-simulation-testing
ln -s "$PWD/skills/doubt"             ~/.agents/skills/doubt-driven-development
ln -s "$PWD/skills/evidence-gated"     ~/.agents/skills/evidence-gated-decisions
ln -s "$PWD/skills/spec-first"         ~/.agents/skills/spec-first
ln -s "$PWD/skills/correctness-first"  ~/.agents/skills/correctness-first-design
ln -s "$PWD/skills/property-tests"     ~/.agents/skills/property-tests-from-examples
ln -s "$PWD/skills/tests-as-data"      ~/.agents/skills/tests-as-data
ln -s "$PWD/skills/acceptance-pipeline" ~/.agents/skills/acceptance-pipeline
ln -s "$PWD/skills/effect-contracts"  ~/.agents/skills/effect-contracts
ln -s "$PWD/skills/ui-proof"           ~/.agents/skills/ui-proof
ln -s "$PWD/skills/code-review"        ~/.agents/skills/code-review
ln -s "$PWD/skills/done-gate"          ~/.agents/skills/done-gate
ln -s "$PWD/skills/explain-back"       ~/.agents/skills/explain-back
ln -s "$PWD/skills/ai-practice"        ~/.agents/skills/ai-practice

# Claude Code: link each skill into ~/.claude/skills instead (spec-first finds `pi` or `claude` itself for its reviewer)
```

`skills/adversarial-sdlc` needs `pi` (or another CLI via `SDLC_RUNNER_<role>`), Python 3.9+, Docker or
macOS `sandbox-exec`, and for the Kotlin defaults JDK 21 and Gradle. Model gateway: `SDLC_GATEWAY_URL`
(see the skill's README). Unit tests: `python3 skills/adversarial-sdlc/tests/<name>_unit_test.py`;
some need `ast-grep` on `PATH`.
`skills/code-review` needs only Python 3.9+: `python3 skills/code-review/tests/<name>_unit_test.py`, then `python3 skills/code-review/tests/planted_bugs.py` (mutation check) (CI runs both).
`skills/explain-back` and `skills/ai-practice` need only Python 3.9+ (and git for `explain_back.py check`): `python3 skills/explain-back/tests/test_explain_back.py`, `python3 skills/ai-practice/tests/test_practice.py`, `python3 skills/ai-practice/scripts/practice.py rubric`.
`skills/regen` needs Python 3.9+ and git: `python3 skills/regen/tests/test_<name>.py` (script fixtures, structure, hygiene, probe graders; CI runs all). Its Kotlin examples are compiled and run against stub classes by `bash skills/regen/tests/run_kotlin.sh` (JDK 21; the `@Disabled` flagged-rule example compiles only). Each sub-skill has `evals/probes.json` and an `evals/candidates/regen-<sub>.json`; live A/B: `python3 scripts/skill_ab.py regen/<sub>` (costs tokens).
`skills/dst` free gates (CI runs all): `skills/dst/tests/test_probes.py` (probe graders both ways, every `expect` group answerable from the skill), `test_python_template.py`, `test_seed_sweep.py`, and `scripts/check_skills.py` pins, budget and forbid list from `skills/dst/tests/golden.json`. The Kotlin templates are compiled and run (engine self-tests, skeleton sweep, mutant catches) by `bash skills/dst/tests/run_kotlin.sh` (JDK 21, downloads Gradle and dependencies; the `@Tag("docker")` conformance test is compiled but not run). The live probe A/B for the new dst text is `evals/candidates/dst-skill.json` (label the PR `eval`).
`skills/acceptance-pipeline` needs Python 3.9+ and Git (`python3 skills/acceptance-pipeline/tests/test_risk_gate.py`); its `templates/pglite-db.ts` is a TypeScript template, not run by this repo's CI.

`skills/tests-as-data` needs only Python 3.9+ (and git for `guard.py --base`): `python3 skills/tests-as-data/tests/test_tests_as_data.py` (CI runs it).
`skills/done-gate` needs Python 3.9+, git and `pyyaml`: `python3 skills/done-gate/tests/test_done_gate.py`, `python3 skills/done-gate/tests/test_detect.py`, then `python3 skills/done-gate/tests/planted_bugs.py` (219 hand-written mutants, each must be caught; CI runs all three). Hooks are installed with `python3 skills/done-gate/scripts/install.py` (`--harness omp|pi` for omp or Pi); the extension tests are `bun skills/done-gate/tests/omp_extension.test.ts` and `bun skills/done-gate/tests/pi_extension.test.ts`.
`skills/spec-first` needs only Python 3.9+, git and bash: `python3 skills/spec-first/tests/test_spec_first.py`, then
`python3 skills/spec-first/tests/planted_bugs.py` (CI runs both); `evals/run_evals.py` drives a live `pi` session and costs tokens.

### Checks and evals (all skills)

**Is each skill worth loading?** See `evals/README.md` and the generated `evals/STATUS.md`. In short: advice witnesses
(free, CI) prove the checkable advice is correct (ignoring it misses a planted bug, following it catches it, the fixed
code passes); outcome tasks (laptop, committed ledger) measure whether an agent does the work better with the skill than
without it or with a same-length control. CI never calls a model.

- `python3 scripts/check_skills.py`: deterministic, stdlib only, run in CI. It checks frontmatter, unique names, a
  README install line for each skill, no private strings, and, where `skills/<dir>/tests/golden.json` exists: pinned
  text, a size budget, and hand-offs to other skills (each one must exist and still be named in the SKILL.md).
  `--self-test` plants one bug per check in a temp copy and fails if any survives.
- `python3 scripts/skill_ab.py <dir> [--samples 3]`: smoke test only (costs tokens): does the skill's text reach the
  model? Keyword recall is not evidence of value; that is what `evals/outcome/` measures. It answers `skills/<dir>/evals/probes.json`
  in fresh `pi` sessions, once with only that skill loaded and once with none, and grades with fixed substring groups,
  never a model. Results go to `results/` (gitignored). Measured deltas are in each skill's `evals/README.md`.
  `--with-path DIR` loads another skill in the `with` arm (same probes); `--out FILE` sets the results file.
- `python3 scripts/split_skill.py split|check <skill_dir> <out_dir>`: progressive disclosure for a long SKILL.md. Keeps the
  core sections, moves the rest to `reference/sections/` with one pointer line each; `check` proves the split is lossless.
  `skills/doubt` is built this way (A/B-proven, see below).
- `evals/harness-ab/`: pre-registered live A/B of two ideas from arXiv 2609.00006 (load less up front; rules as a lint
  script). Tooling tests run in CI (`python3 evals/harness-ab/test_harness_ab.py`); the live run costs tokens. Verdicts:
  `evals/harness-ab/RESULTS.md`; rejected changes: `evals/negative-results.md`.

### Adopting something new: candidate -> eval -> deterministic gate

| Workflow | When | What | Model calls |
|---|---|---|---|
| `evidence.yml` | push/PR | advice witnesses, claims registry, outcome graders + ledger verdicts, `evals/STATUS.md` current (see `evals/README.md`) | none |
| `skills.yml`, `eval-gate.yml`, `skill-suites.yml` | push/PR | skill checks; `evals/test_gate.py` (verdicts, registration, properties, `skill_ab` -> gate through `evals/fake_pi.py`); `scout/test_scout.py`; the adversarial-sdlc and evidence-gated suites | none |
| `eval.yml` | PR touching `evals/candidates/`, or by hand | each added/changed `evals/candidates/<id>.json`: `evals/gate.py` on its committed `evals/candidates/results/<id>.json` (produced on a laptop by `evals/run_candidate.py`) | none |
| `scout.yml` | Mondays | `scout/scout.py`: GitHub, HN, arXiv (`scout/sources.json`), minus anything already seen, ranked by keywords + stars gained per week (from the star snapshot hidden in the previous issue) ; papers listed separately from Semantic Scholar searches (last 6 months, most cited first, at least 10 citations), as a `scout` issue. Optional secret `S2_API_KEY` avoids the shared rate limit | none |
| `triage.yml` | after `scout.yml`, or by hand | `scout/triage.py`: a model nominates each new scout item `A_use` / `B_adopt_ideas` / `C_discard` (strict JSON schema, then fixed guardrails: A needs a GitHub repo, confidence >= 0.6 and an overlapping skill with probes), appends it to `evals/triage/<date>.jsonl` and opens one PR via `scripts/triage_pr.sh`; an A also drafts `evals/candidates/_draft-<id>.json`. It never adopts: only `evals/gate.py` can. Needs `EVAL_MODEL`, `ANTHROPIC_API_KEY` and "Allow Actions to create PRs"; skips without them | tokens (capped by `--max-cost`) |

1. Copy `evals/candidates/_template.json` to `<id>.json`: source, a one-sentence claim, the skill whose probes test it,
   an optional outside skill pinned to a full commit sha (`fetch` + `with_path`), samples, thresholds.
2. Commit it before running. The gate refuses a candidate file that differs from HEAD, probes that changed since the
   run, and an unpinned model.
3. Run `evals/run_candidate.py` on a laptop, commit `evals/candidates/results/<id>.json`, and open a PR (`eval.yml` gates it). Verdicts: `ADOPT` (exit 0); `CEILING`, `NO_DELTA`, `REGRESSION`, `TOO_COSTLY`,
   `INCONCLUSIVE` (exit 1). Probes marked `"split": "heldout"` must not regress and are never tuned against.
4. Not adopted: paste the printed line into `evals/negative-results.md` and drop the change.

Local: `EVAL_PI_ARGS='["--model","provider/id"]' python3 evals/run_candidate.py evals/candidates/dst-skill.json`, then
`python3 evals/gate.py evals/candidates/dst-skill.json evals/candidates/results/dst-skill.json`.

## Snippets

| Path | What |
|---|---|
| `snippets/board_to_pdf.py` | Drive a real browser, log in once, print a canvas app (Miro) board to PDF. |
| `snippets/copy_board.py` | Copy board items through the REST API when native export is disabled. |
| `snippets/run.sh` | One-shot venv + Playwright wrapper for `board_to_pdf.py`. |
| `snippets/grafana-okta-export.cjs` | Guided SSO login → read-only export of one Grafana org via its provisioning API → logout. |

No browser profiles, cookies, exports or board PDFs are stored here.

## Restate

| Path | What |
|---|---|
| `restate/register-kafka-subscriptions.sh` | Idempotent Kafka→service subscription registration through the admin API; checks first, treats 409 as success, waits for admin readiness. |
| `docs/restate-operations.md` | Invocation triage, timeout settings, subscription ordering, and the metadata `data-loss` failure mode with recovery options. |

## Benchmarks

`benchmarks/cryptographic` is a JMH harness comparing BLAKE3 and BouncyCastle digests, with a
collision benchmark. Build with the Gradle wrapper; results are not committed.

## See also
Companion repo: [agent-knowledge-map](https://github.com/squarepegg/agent-knowledge-map), a map of everything your coding agents know, checked against the code and scored by evals.
