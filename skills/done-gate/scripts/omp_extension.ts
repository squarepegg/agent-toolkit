/**
 * done-gate for omp: the Stop and PostToolUse gates of done_gate.py, wired to omp's extension events (omp ignores the `hooks` key of Claude settings).
 * Thin on purpose: all policy (which repos, checks, counters, messages) lives in done_gate.py `omp-stop` / `omp-edit`; this file only moves JSON.
 *   session_stop  -> done_gate.py omp-stop   blocks the stop with the failing output, or asks for one more turn to report a stand-down
 *   tool_result   -> done_gate.py omp-edit   after edit/write/ast_edit: records the repo, feeds lint failures back as additionalContext
 * Install: python3 install.py --harness omp [--config PATH] [--state PATH]  (writes a wrapper into ~/.omp/agent/extensions that calls register() with those paths).
 * Without a wrapper (omp -e this-file) paths come from the environment, as for the Claude hooks.
 * A gate that cannot run (python3 or pyyaml missing, crash, timeout) is reported as "NOT verified", never treated as a pass.
 */
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { spawn } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export interface DoneGateOptions {
	python?: string;
	script?: string;
	config?: string;
	state?: string;
}

type Reply = { ok: true; out: Record<string, unknown> | null } | { ok: false; error: string };

const STOP_TIMEOUT_MS = 600_000;
const EDIT_TIMEOUT_MS = 90_000;
const EDIT_TOOLS: Record<string, true> = { edit: true, write: true, ast_edit: true };

function runGate(opts: DoneGateOptions, mode: string, payload: unknown, timeoutMs: number, signal?: AbortSignal): Promise<Reply> {
	const script = opts.script ?? join(dirname(fileURLToPath(import.meta.url)), "done_gate.py");
	const env: Record<string, string | undefined> = { ...process.env };
	if (opts.config) env.DONE_GATE_CONFIG = opts.config;
	if (opts.state) env.DONE_GATE_STATE = opts.state;
	const { promise, resolve } = Promise.withResolvers<Reply>();
	let settled = false;
	let stdout = "";
	let stderr = "";
	const finish = (reply: Reply) => {
		if (settled) return;
		settled = true;
		clearTimeout(timer);
		signal?.removeEventListener("abort", onAbort);
		resolve(reply);
	};
	const child = spawn(opts.python ?? "python3", [script, mode], { env, stdio: ["pipe", "pipe", "pipe"] });
	const onAbort = () => {
		child.kill();
		finish({ ok: false, error: "aborted" });
	};
	const timer = setTimeout(() => {
		child.kill();
		finish({ ok: false, error: `timed out after ${timeoutMs / 1000}s` });
	}, timeoutMs);
	signal?.addEventListener("abort", onAbort, { once: true });
	child.stdout.on("data", chunk => (stdout += chunk));
	child.stderr.on("data", chunk => (stderr += chunk));
	child.on("error", err => finish({ ok: false, error: err.message }));
	child.on("close", code => {
		if (code !== 0) return finish({ ok: false, error: `exit ${code}: ${stderr.trim().split("\n").slice(-5).join(" | ")}` });
		if (!stdout.trim()) return finish({ ok: true, out: null });
		try {
			finish({ ok: true, out: JSON.parse(stdout) });
		} catch {
			finish({ ok: false, error: `unparseable output: ${stdout.slice(0, 200)}` });
		}
	});
	child.stdin.on("error", () => {});
	child.stdin.end(JSON.stringify(payload));
	return promise;
}

export function register(pi: ExtensionAPI, opts: DoneGateOptions = {}): void {
	pi.on("session_stop", async (event, ctx) => {
		const reply = await runGate(
			opts,
			"omp-stop",
			{ session_id: event.session_id, cwd: ctx.cwd, host_pid: process.pid, stop_hook_active: event.stop_hook_active },
			STOP_TIMEOUT_MS,
			event.signal,
		);
		if (!reply.ok) {
			if (event.stop_hook_active || reply.error === "aborted") return;
			return { continue: true, additionalContext: `done-gate could not run (${reply.error}). Work is NOT verified: say so to the user.` };
		}
		const out = reply.out;
		if (!out) return;
		if (out.decision === "block") return { decision: "block", reason: String(out.reason ?? "done-gate: checks failed") };
		if (out.continue) return { continue: true, additionalContext: String(out.additionalContext ?? "") };
	});

	pi.on("tool_result", async (event, ctx) => {
		if (event.isError || !Object.hasOwn(EDIT_TOOLS, event.toolName)) return;
		const reply = await runGate(
			opts,
			"omp-edit",
			{ session_id: ctx.sessionManager.getSessionId(), cwd: ctx.cwd, host_pid: process.pid, tool_name: event.toolName, input: event.input },
			EDIT_TIMEOUT_MS,
		);
		if (!reply.ok) return { additionalContext: `done-gate lint could not run (${reply.error}); the edit is NOT linted.` };
		const text = reply.out?.additionalContext;
		if (typeof text === "string" && text) return { additionalContext: text };
	});
}

export default function (pi: ExtensionAPI): void {
	register(pi);
}
