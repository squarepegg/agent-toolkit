// node --test skills/handoff/tests/handoff_core.test.ts   (Node >= 22.6 strips types)
import test from "node:test";
import assert from "node:assert/strict";
import * as c from "../scripts/handoff_core.ts";

const P = "/tmp/h.md";

test("stop phrases match, ordinary text does not", () => {
	for (const t of ["stopping", " Stopping. ", "signing off!", "done for today", "wrapping up"]) assert.ok(c.isStopPhrase(t), t);
	for (const t of ["stopping the server fails", "don't stop", "keep going", "", "stop"]) assert.ok(!c.isStopPhrase(t), t);
});

test("stop phrase appends the instruction and marks the session handled", () => {
	const s = c.newState();
	const out = c.onInput(s, "stopping", P)!;
	assert.match(out, /^stopping\n\nWrite a handoff document to \/tmp\/h\.md/);
	assert.ok(s.prompted);
	assert.equal(c.onInput(s, "fix the bug", P), undefined);
});

test("threshold: nothing mid-task; one prompt when the agent finishes; never twice", () => {
	const s = c.newState();
	assert.equal(c.onTurnEnd(s, 100_000, 120_000), false);
	assert.equal(c.onAgentEnd(s, 100_000), undefined);
	assert.equal(c.onTurnEnd(s, 130_000, 120_000), true);
	const msg = c.onAgentEnd(s, 130_000)!;
	assert.match(msg, /run \/handoff/);
	assert.match(msg, /130K/);
	assert.equal(c.onTurnEnd(s, 150_000, 120_000), false);
	assert.equal(c.onAgentEnd(s, 150_000), undefined);
});

test("unknown usage never triggers", () => {
	const s = c.newState();
	assert.equal(c.onTurnEnd(s, null, 120_000), false);
	assert.equal(c.onTurnEnd(s, undefined, 120_000), false);
});

test("/handoff suppresses the later prompt and carries the goal", () => {
	const s = c.newState();
	c.onTurnEnd(s, 200_000, 120_000);
	const m = c.onCommand(s, "  ship the PR ", P);
	assert.match(m, /Next session's goal: ship the PR/);
	assert.equal(c.onAgentEnd(s, 200_000), undefined);
});

test("threshold and path from env", () => {
	assert.equal(c.thresholdFrom({}), 120_000);
	assert.equal(c.thresholdFrom({ HANDOFF_TOKENS: "50000" }), 50_000);
	assert.equal(c.thresholdFrom({ HANDOFF_TOKENS: "abc" }), 120_000);
	assert.equal(c.handoffPath({ HANDOFF_DIR: "/x" }, "/a/proj", new Date("2026-01-02T03:04:05.678Z")), "/x/proj/2026-01-02T03-04-05-678Z.md");
});
