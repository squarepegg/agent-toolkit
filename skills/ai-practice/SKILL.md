---
name: ai-practice
description: Use when asked how well you work with AI agents, "am I using AI well", "am I getting better", "what should I change", at a weekly review of your agent sessions, before relying on a claim about AI and productivity or learning, or when starting work in an unfamiliar domain with an agent. Evidence-tiered practices, a weekly check against your own baseline that ends in one experiment, and a predict-then-measure log. Not for judging a team or a person's performance.
---

# AI practice

Measure how you work with agents, not only what they produce. Felt progress is a poor instrument: in a randomized trial developers believed AI sped them up while it slowed them, and agent-built work feels understood because you approved it. So: every practice here carries a source and a tier, counts replace feelings, and the output is one experiment.

## Rules

- A practice with no source is not a practice. `scripts/practice.py rubric` fails items without an https source, a tier (A randomized or replicated, B observational or survey, C vendor or practitioner, D one case or folk), a caveat and a verified flag. `verified: false` is a lead: say so, never present it as established.
- Say "consistent with", not "proves". Most of the evidence for what works is tier C; the causal evidence (tier A) is about learning, not output.
- The review is advisory and compares you with your own earlier weeks, never with a target. Do not optimise a count: a metric you chase stops measuring (the counts are proxies, the rubric marks them `proxy`). Rotate the experiment weekly.
- Never use these counts on someone else.

## Weekly review

1. Get weekly counts as JSON (`{"weeks": [{"week": "2026-W48", "metrics": {...}}]}`) from whatever observes your sessions; metric names are in `rubric.json`. Any tool can produce the file; none is required.
2. `python3 scripts/practice.py review COUNTS.json`: each practice is HOLD, WATCH (worse than your median of up to 8 earlier weeks by at least its floor) or DRIFT (two weeks running), with its tier. Practices with no metric are measured by hand.
3. It prints exactly one experiment, taken from the worst verified practice of tiers A to C (DRIFT before WATCH, better tier first); with nothing flagged, a verified A to C practice you cannot measure yet. Run it for a week; then repeat.

## Learning mode (unfamiliar concept)

When a concept is new, before delegating the build: ask for the explanation (not code), write a small version yourself, and only then let the agent build. Delegating first is the pattern that scored lowest on comprehension; asking for code and then asking follow-up questions, or asking conceptual questions only, scored highest. Afterwards run `explain-back` on the files that carry the concept.

## Predict, then measure

`practice.py calibrate log LABEL --est MIN --conf 0-1 (--ai yes|no | --flip)` before the task, `close ID --actual MIN --good yes|no` after, `refuse LABEL` for a task you would not do without AI, `report` for the Brier score, estimate error, AI versus no-AI and refusals. Log first, then flip. Under 20 closed tasks it is noise, and refusals bias the no-AI arm (the same selection effect that stopped METR's 2026 follow-up measuring speedup).

## Hand-offs

- `explain-back`: before shipping or presenting agent-built work, answer closed-book and get graded blind; its `check` can gate a large change in `done-gate`.
- `done-gate`: enforce the checks behind verify-before-done; start in `mode: advisory`.
- `evidence-gated-decisions`: when a practice change is a real trade-off.

## Test

`python3 tests/test_practice.py` (stdlib only, no model).
