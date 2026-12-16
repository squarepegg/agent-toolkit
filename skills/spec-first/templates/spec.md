# <Feature in a few words>

Status: draft

## Goal
<The problem, the result, and who or what it affects.>

## Decisions
- D1: <A decision the user made> (confirmed)
- D2: <A default the user did not confirm> (assumed)

## Requirements
- R1: <A behaviour a person or a test can observe; not a step of the implementation>

## Edge cases
- E1: <case> -> <what must happen>

## Out of scope
- <What this work does not do>

## Constraints
- Reference: <a file that already does a similar thing>
- Structure: agent-owned inside this change; only the checks below constrain it
- Tests: tests/**, **/*_test.*

## Checks
- C1 [R1, E1]: `<exact command>` -> exit 0; stdout contains "<text that means pass>"
- C2 [R1]: manual: <action in the running app> -> see: <what to see>

## Open questions
- (none)

## Deviations
