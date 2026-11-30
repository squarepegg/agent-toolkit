---
name: ui-proof
description: Prove a UI change or UI bug fix on the iOS Simulator with captured evidence, not a green build. Capture a before and after screenshot (or video) of the same screen, then a script, not the agent's prose, decides whether the proof is complete (both phases present, non-empty, and the after differs from the before). Use when a change touches a view, navigation, layout, an accessibility identifier or a reported visual bug in an iOS/SwiftUI app, when asked to "show it works", "prove the fix", "screenshot before/after", or when a PR needs visual evidence. Not for logic-only changes (run the tests) and not a replacement for UI tests; it is the human-reviewable record next to them.
---

# UI proof

Compiling and passing tests does not show the screen looks or behaves right. For any change the user can see, leave
evidence a reviewer can open: the same screen **before** and **after**, captured from the running app. Idea from
Shopify's "We gave AI agents a mobile dev environment" (agents reproduce, record the broken state, fix, repeat the
same steps). Needs macOS, Xcode (`xcrun simctl`), Python 3.9+.

`P=<skill>/scripts/proof.py`; evidence directory `DIR` defaults to `./.proof` (add it to `.gitignore`; attach files
to the PR or hand them to the user, never commit them).

## Steps
1. **Boot** the simulator the project already uses (its `SIM_NAME`/`SIM_OS` or scripts, e.g. `scripts/lib.sh`):
   `python3 $P boot "iPhone 17 Pro"` prints the UDID. Install and launch the app with the project's own command; this
   skill does not build.
2. **Before** (stash or checkout the base, or use the current tree if the bug is reproducible there): reach the screen,
   `python3 $P shot before <name>`; for motion or a flow use `python3 $P rec before <name> start`, perform the steps,
   `... stop`. Reuse one `<name>` per scenario and drive it the same way both times: launch args, deep link, UI test
   or `simctl openurl`, never ad-hoc taps that differ run to run. Start every capture from the same app state: a fresh
   install (`xcrun simctl uninstall booted <bundle id>`, then install and launch, or the project's own reset flag).
3. **Change** the code, rebuild, reset app data the same way, relaunch.
4. **After**: the identical capture with phase `after` and the same `<name>`.
5. **Gate**: `python3 $P check` exits 0 only if every `<name>` has both phases, every file is non-empty, and each
   after differs from its before (same bytes = the capture or the fix did nothing). It writes `DIR/EVIDENCE.md`
   (names, sizes, sha256). Exit non-zero = proof incomplete: say so, do not claim the fix is verified.
6. Report the paths and look at the images yourself before saying it works; `check` proves they differ, not that the
   difference is the right one.

## Rules
- New feature with no "before": capture only `after` and run `check --after-only`; say it is not a regression proof.
- Never edit or recapture a `before` after the change to make `check` pass; rerun the whole scenario.
- Leftover app data (onboarding done, view counters, badges, caches, last-opened times) makes the after differ for
  reasons that are not the fix, and `check` still passes. Reset before every capture, not only the first.
- Status bar clock and battery differ per shot. `boot` sets a fixed status bar (`simctl status_bar override`) so
  diffs are the app's, not the clock's.
- Simulator hangs at launch or `simctl list` stalls: see the project notes first (LaceUp: clone dirs in
  `~/Library/Developer/XCTestDevices`); `xcrun simctl shutdown all` and retry once, then report the blocker.
- Do not leave a recording running: `rec ... stop` before finishing, or the file is truncated.
- Output is evidence, not a test. Keep UI tests as the regression guard (`tests-as-data` for golden screens).
