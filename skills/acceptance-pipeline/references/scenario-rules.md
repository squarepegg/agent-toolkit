# Scenario review rules

Own-words checklist, synthesized from Cucumber's "better Gherkin" guidance, Dan North's "Introducing BDD", Seb Rose's BRIEF,
Automation Panda's Gherkin 101, and Farley's ATDD guide. Not copied from any skill. Cite by number in reviews ("breaks S7").
Rules marked (smell) ask for a look, not a fix. Examples use a webshop; map to the project's own vocabulary.

## Behaviour
- S1 One behaviour per scenario. A second act is a second scenario.
- S2 If one act has consequences under different business rules, one scenario per rule.
- S3 Same act from a different starting state is a different scenario.
- S4 Each scenario sets up its own state. No dependence on another scenario or on shared data.
- S5 Preparatory actions are `Given` facts, not `When` steps. If an action is under test, assert its result.
- S6 The role that normally performs the act performs it. Add a scenario for another role only if its permissions or result differ.

## Steps
- S7 Order: Givens, one When, Thens.
- S8 A Given states what exists, not how it got there ("a customer has an empty cart", not "registers, logs in, creates a cart").
- S9 The When is one act in the business's own name (`placeOrder`, not "click Submit").
- S10 Assert the outcome where its intended observer sees it (response, email, file, other system), not an internal sign of it.
- S11 One fact per step.
- S12 (smell) More than about five steps: look for a second behaviour or detail the rule does not need.

## Wording
- S13 What the user does, not how they work the screen. Test: could a robot shopping in a physical store satisfy it? (Farley)
- S14 Authentication is setup unless signing in is the behaviour.
- S15 Third person, present tense, actor first.
- S16 One business vocabulary, consistently. No selectors, URLs, table names, status codes unless the rule is about them.
- S17 Concrete, meaningful values where the rule depends on them; nothing else (no incidental data).

## Titles and structure
- S18 Title says who does what. (smell) "and"/"or" in a title: two behaviours?
- S19 A rule title is a sentence that can be true or false.
- S20 Group by capability, not by screen.
- S21 Background holds only Givens every scenario in scope needs.
- S22 Scenario Outline only when every row runs identical steps and only values change; each row is a different case.
- S23 Tags have a documented purpose.

## Agent-specific additions
- S24 Every scenario traces to a requirement or edge-case ID that a human approved. No ID, no scenario.
- S25 Every scenario has at least one failure-path sibling grounded in a real condition, or a stated reason none exists.
- S26 No assertion on exact message wording unless the wording is the requirement (over-specifying makes the agent bend code to strings).
- S27 (smell) Expected values copied from the current implementation's output: confirm them against an oracle other than the code.
