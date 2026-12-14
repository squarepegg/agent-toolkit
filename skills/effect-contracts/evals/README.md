# Evals: effect-contracts

- Deterministic: `scripts/check_skills.py` (pins, budget, hand-offs in `tests/golden.json`) and
  `scripts/test_skill_tools.py`. `answer-pass.md` and `answer-fail.md` are hand-written witnesses that pin the grader
  both ways; unlike other skills they are not answers from a live A/B.
- Live A/B: not run yet. `python3 scripts/skill_ab.py effect-contracts --samples 3` costs tokens.
- Method evidence: the contracts and fault matrices described in the skill were built and run in the `agent-effects`
  library's examples (email over a real SMTP socket, SQLite writes with seven implementations).
