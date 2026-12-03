/**
 * omp_extension.ts against the real done_gate.py: a fake `pi` collects the handlers, real git repos and subprocesses, no mocks of the gate.
 * Run: bun skills/done-gate/tests/omp_extension.test.ts   (needs python3 + pyyaml + git; CI runs it with setup-bun). Exits non-zero on the first failed assertion.
 */
import assert from "node:assert/strict";
import { join } from "node:path";
import { writeFileSync } from "node:fs";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { register } from "../scripts/omp_extension.ts";
import { makeFixture } from "./fixture.ts";

type Out = { decision?: string; reason?: string; continue?: boolean; additionalContext?: string } | undefined;
type Handler = (event: object, ctx: object) => Promise<Out>;

const { work, repo, config, state } = makeFixture("dg-omp-");

function load(opts: Record<string, string | number> = {}) {
	const handlers: Record<string, Handler> = {};
	register({ on: (name: string, fn: Handler) => (handlers[name] = fn) } as unknown as ExtensionAPI, { config, state, ...opts });
	return handlers;
}
// omp sessions often start outside any repo: the cwd here is `work`, not `proj`.
const ctx = { cwd: work, sessionManager: { getSessionId: () => "s1" } };
const stopEvent = (extra: Record<string, unknown> = {}) => ({ session_id: "s1", stop_hook_active: false, signal: new AbortController().signal, ...extra });

const h = load();

// tool_result: lint feedback for an edit, nothing for other tools or failed edits
writeFileSync(join(repo, "bad.py"), "def (:\n");
const lint = await h.tool_result({ toolName: "write", isError: false, input: { path: "proj/bad.py" } }, ctx);
assert.match(lint?.additionalContext ?? "", /lint failed on bad\.py/);
assert.equal(await h.tool_result({ toolName: "bash", isError: false, input: { path: "proj/bad.py" } }, ctx), undefined);
assert.equal(await h.tool_result({ toolName: "write", isError: true, input: { path: "proj/bad.py" } }, ctx), undefined);

// session_stop: the edit above recorded proj, so a stop from a non-repo cwd is still gated
const blocked = await h.session_stop(stopEvent(), ctx);
assert.equal(blocked?.decision, "block");
assert.match(blocked?.reason ?? "", /flag/);
writeFileSync(join(repo, "ok.flag"), "x");
assert.equal(await h.session_stop(stopEvent({ stop_hook_active: true }), ctx), undefined);

// a gate that cannot run is "NOT verified", never a pass; the re-stop does not nag again
const broken = load({ python: join(work, "no-such-python") });
writeFileSync(join(repo, "f.txt"), "2");
const notRun = await broken.session_stop(stopEvent(), ctx);
assert.equal(notRun?.continue, true);
assert.match(notRun?.additionalContext ?? "", /NOT verified/);
assert.equal(await broken.session_stop(stopEvent({ stop_hook_active: true }), ctx), undefined);
const unlinted = await broken.tool_result({ toolName: "write", isError: false, input: { path: "proj/bad.py" } }, ctx);
assert.match(unlinted?.additionalContext ?? "", /NOT linted/);

// an aborted stop returns quietly
const aborted = new AbortController();
aborted.abort();
assert.equal(await h.session_stop(stopEvent({ signal: aborted.signal }), ctx), undefined);

// omp drops a handler's answer after 30s, so a gate slower than that must answer in time ("still running") and the next stop collects the result
const slow = makeFixture("dg-omp-slow-");
const go = join(slow.work, "go");
writeFileSync(slow.config, ["max_blocks: 3", "repos:", "  proj:", "    checks:", `      - {name: slow, cmd: [sh, -c, "while [ ! -f ${go} ]; do sleep 0.05; done; test -f ok.flag"]}`, ""].join("\n"));
const slowCtx = { cwd: slow.work, sessionManager: { getSessionId: () => "s2" } };
const slowStop = (waitS: number) => load({ config: slow.config, state: slow.state, stopWaitS: waitS }).session_stop(stopEvent({ session_id: "s2" }), slowCtx);
writeFileSync(join(slow.repo, "f.txt"), "2");
await load({ config: slow.config, state: slow.state }).tool_result({ toolName: "write", isError: false, input: { path: "proj/f.txt" } }, slowCtx);
const started = Date.now();
const pending = await slowStop(0.5);
assert.equal(pending?.decision, "block");
assert.match(pending?.reason ?? "", /still running/);
assert.ok(Date.now() - started < 10_000, "the stop must answer long before the check can finish");
writeFileSync(go, "");
const collected = await slowStop(20);
assert.equal(collected?.decision, "block");
assert.match(collected?.reason ?? "", /checks failed \(1\/3\)/);

console.log("omp_extension: ok");
