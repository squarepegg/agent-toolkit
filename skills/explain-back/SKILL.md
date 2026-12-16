---
name: explain-back
description: Use before shipping, submitting or presenting work that agents helped build, when preparing for an interview or review of it, after a session where you only approved agent output, or when asked "do I actually understand this", "quiz me on what we built", "am I ready to defend this". Closed-book check that you can explain the concepts, decisions and code, graded blind, with calibration of how well you thought you knew it.
---

# Explain-back

Agents make approving feel like understanding. Evidence: in a randomized trial (Shen & Tamkin, Anthropic, arXiv 2601.20245, n=52) AI-assisted developers scored 15% lower on conceptual, code-reading and debugging questions, with no significant speedup; interaction patterns that kept learning asked for explanations or comprehension follow-ups. Re-reading agent-written summaries feels like learning and is not retrieval: taking a memory test improves long-term retention more than restudying (Roediger & Karpicke 2006, lab studies on prose; transfer to code is assumed). This skill forces retrieval: you answer cold, a blind grader scores you, and your confidence is compared with your score.

## Rules

- The agent is NEVER the answerer, and the grader is a fresh session with no tools, ideally another model family than the question generator.
- Closed book. No agent, no notes, no code open while answering. `skip` is an honest answer and scores 0.
- Rate confidence (1-5) before writing each answer. Overconfidence is the finding that matters most.
- Plain words, no algebra: the idea, why it is used here, one consequence. If you cannot do that you have a gap.
- A fail means read, build or experiment until you can answer, then `ask` again. Do not regenerate the questions to get an easier set.

## Steps (CLI: `scripts/explain_back.py`, stdlib only, harness-agnostic)

1. `init NAME --root REPO --paths FILE... [--focus "HDR, ring buffer"]`: pick the 3-8 files that carry the concepts and decisions (spec/design doc plus the core code). Writes the generator prompt. Running `init` again for the same NAME (the files changed) starts a new question set: the old key, rounds and history move to `archive/`, so an earlier pass never vouches for new contents.
2. Generate questions with any model (or set `EXPLAIN_BACK_GEN_CMD`), `ingest NAME FILE`. Every question must quote the source verbatim; ungrounded questions are rejected. Questions and the answer key are stored separately so you do not see the key.
3. `ask NAME`: fill `answers.md` (confidence first, then answer).
4. `grade NAME`, run the printed prompt in a fresh toolless session (or set `EXPLAIN_BACK_GRADE_CMD`), `ingest-grade NAME FILE`. Credit quotes must appear in your answer; the score and gate are computed, not judged. Exit 1 means gate failed: every core question and the mean must reach the threshold registered at `init` (default 0.7).
5. Later: `due` lists questions to retry at 2, 14, then 60 days after consecutive passes; `ask NAME --due`.

State is in `$EXPLAIN_BACK_HOME` (default `~/.local/share/explain-back`), outside the repo under test.

## As a done-gate check

`explain_back.py check --repo DIR [--name NAME] [--base HEAD] [--min-lines 150] [--ignore GLOB]` exits 0 for a small change (under `--min-lines` changed lines, lockfiles ignored) and, for a large one, only if project NAME (default: the repo directory name, so `init` with that name) has a passing graded round, none of the quizzed files changed since the questions were made, and under `--min-lines` changed lines sit outside them. Otherwise it exits 1 and says what to do. Put it in `done-gate` as a check, starting with `mode: advisory`:

```yaml
repos:
  my-repo:
    mode: advisory
    checks:
      - name: explain-back
        cmd: [python3, /path/to/skills/explain-back/scripts/explain_back.py, check, --repo, .]
```

It is a nudge to understand what you are about to ship, not proof you do: a passing round means you answered these questions, from these files, once.

## When it applies

- Before submitting a take-home or opening a large PR built with agents.
- Before an interview or review of that work.
- After a stretch of sessions that were mostly approvals.

Skip for throwaway work you will not need to defend or maintain.

## Limits

- The question set comes from the same artifacts you built; it checks you understand what exists, not whether it is right.
- LLM grading is checked only for grounding (quotes exist) and completeness, not for fairness; spot-check low scores.
- Calibration across a few questions is noisy; read the trend over rounds.
