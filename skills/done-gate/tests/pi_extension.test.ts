/**
 * pi_extension.ts against the real done_gate.py: a fake `pi` collects the handlers, real git repos and subprocesses, no mocks of the gate.
 * Run: bun skills/done-gate/tests/pi_extension.test.ts   (needs python3 + pyyaml + git; CI runs it with setup-bun). Exits non-zero on the first failed assertion.
 */
import assert from "node:assert/strict";
import { rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { register } from "../scripts/pi_extension.ts";
import { makeFixture } from "./fixture.ts";

type Entry = { type: string; customType?: string; content?: string; display?: boolean };
type Out = { entries?: Entry[]; continue?: boolean; content?: { type: string; text: string }[] } | undefined;
type Handler = (event: object, ctx: object) => Promise<Out> | Out;

const { work, repo, config, state } = makeFixture("dg-pi-", 2);

function load(opts: Record<string, string> = {}) {
	const handlers: Record<string, Handler> = {};
	register({ on: (name: string, fn: Handler) => (handlers[name] = fn) } as unknown as ExtensionAPI, { config, state, ...opts });
	return handlers;
}
// Pi sessions can start outside any repo too: the cwd here is `work`, not `proj`.
const ctx = { cwd: work, sessionManager: { getSessionId: () => "s1" } };
const settle = (extra: Record<string, unknown> = {}) => ({ type: "agent_before_settle", entries: [{ type: "custom", customType: "earlier" }], continue: false, outcome: "completed", ...extra });
const note = (out: Out): string => out?.entries?.find(e => e.customType === "done-gate")?.content ?? "";

let h = load();

// tool_result: lint text is appended to the result the model sees; nothing for other tools or failed calls
writeFileSync(join(repo, "bad.py"), "def (:\n");
const result = { toolName: "write", isError: false, input: { path: "proj/bad.py" }, content: [{ type: "text", text: "Wrote 8 bytes" }] };
const lint = await h.tool_result(result, ctx);
assert.equal(lint?.content?.[0]?.text, "Wrote 8 bytes");
assert.match(lint?.content?.[1]?.text ?? "", /lint failed on bad\.py/);
assert.equal(await h.tool_result({ ...result, toolName: "bash" }, ctx), undefined);
assert.equal(await h.tool_result({ ...result, isError: true }, ctx), undefined);

// agent_before_settle: the write above recorded proj, so a settle from a non-repo cwd is gated. A failing check is a visible message plus one more turn.
const blocked = await h.agent_before_settle(settle(), ctx);
assert.equal(blocked?.continue, true);
assert.equal(blocked?.entries?.[0]?.customType, "earlier"); // the entries other handlers proposed are kept
assert.equal(blocked?.entries?.at(-1)?.type, "custom_message");
assert.equal(blocked?.entries?.at(-1)?.display, true);
assert.match(note(blocked), /checks failed \(1\/2\)[\s\S]*flag/);

// the re-settle re-runs the checks and keeps blocking until the gate's own budget is spent...
assert.match(note(await h.agent_before_settle(settle(), ctx)), /\(2\/2\)/);
// ...then asks once for a turn to report "NOT verified", and the settle after that goes through
const standDown = await h.agent_before_settle(settle(), ctx);
assert.equal(standDown?.continue, true);
assert.match(note(standDown), /NOT verified/);
assert.equal(await h.agent_before_settle(settle(), ctx), undefined);

// the announcement lives in the gate, so a fresh adapter instance and a new user input stay silent for the same tree
h = load();
assert.equal(await h.agent_before_settle(settle(), ctx), undefined);
await h.input({ type: "input" }, ctx);
assert.equal(await h.agent_before_settle(settle(), ctx), undefined);

// aborted and errored runs are not gated
assert.equal(await h.agent_before_settle(settle({ outcome: "aborted" }), ctx), undefined);
assert.equal(await h.agent_before_settle(settle({ outcome: "error" }), ctx), undefined);

// a passing tree settles quietly
writeFileSync(join(repo, "ok.flag"), "x");
rmSync(join(repo, "bad.py"));
assert.equal(await h.agent_before_settle(settle(), ctx), undefined);

// a gate that cannot run is "NOT verified", never a pass; the re-settle does not nag again
const broken = load({ python: join(work, "no-such-python") });
writeFileSync(join(repo, "f.txt"), "2");
const notRun = await broken.agent_before_settle(settle(), ctx);
assert.equal(notRun?.continue, true);
assert.match(note(notRun), /could not run[\s\S]*NOT verified/);
assert.equal(await broken.agent_before_settle(settle(), ctx), undefined);
await broken.input({ type: "input" }, ctx); // a new user input clears that memory
assert.match(note(await broken.agent_before_settle(settle(), ctx)), /could not run/);
const unlinted = await broken.tool_result({ ...result, input: { path: "proj/f.txt" } }, ctx);
assert.match(unlinted?.content?.[1]?.text ?? "", /NOT linted/);

console.log("pi_extension: ok");
