/**
 * omp_extension.ts against the real done_gate.py: a fake `pi` collects the handlers, real git repos and subprocesses, no mocks of the gate.
 * Run: bun skills/done-gate/tests/omp_extension.test.ts   (needs python3 + pyyaml + git; CI runs it with setup-bun). Exits non-zero on the first failed assertion.
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { register } from "../scripts/omp_extension.ts";

type Out = { decision?: string; reason?: string; continue?: boolean; additionalContext?: string } | undefined;
type Handler = (event: object, ctx: object) => Promise<Out>;

const sh = (cwd: string, ...argv: string[]) => execFileSync(argv[0], argv.slice(1), { cwd, stdio: "pipe" });
const work = realpathSync(mkdtempSync(join(tmpdir(), "dg-omp-")));
const repo = join(work, "proj");
mkdirSync(repo);
for (const argv of [["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]]) sh(repo, "git", ...argv);
writeFileSync(join(repo, "f.txt"), "1");
sh(repo, "git", "add", ".");
sh(repo, "git", "commit", "-qm", "init");
const config = join(work, "gates.yaml");
writeFileSync(
	config,
	[
		"max_blocks: 3",
		"repos:",
		"  proj:",
		"    checks:",
		"      - {name: flag, cmd: [test, -f, ok.flag]}",
		"    lint:",
		'      - {glob: "*.py", cmd: [python3, -m, py_compile, "{file}"]}',
		"",
	].join("\n"),
);

function load(opts: Record<string, string> = {}) {
	const handlers: Record<string, Handler> = {};
	register({ on: (name: string, fn: Handler) => (handlers[name] = fn) } as unknown as ExtensionAPI, { config, state: join(work, "state"), ...opts });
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

console.log("omp_extension: ok");
