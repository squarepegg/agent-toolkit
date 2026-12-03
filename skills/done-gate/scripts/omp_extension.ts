/**
 * done-gate for omp: the Stop and PostToolUse gates of done_gate.py, wired to omp's extension events (omp ignores the `hooks` key of Claude settings).
 * Thin on purpose: all policy (which repos, checks, counters, messages) lives in done_gate.py `omp-stop` / `omp-edit`; this file only moves JSON.
 *   session_stop  -> done_gate.py omp-stop   blocks the stop with the failing output, or asks for one more turn to report a stand-down
 *   tool_result   -> done_gate.py omp-edit   after edit/write/ast_edit: records the repo, feeds lint failures back as additionalContext
 * Install: python3 install.py --harness omp [--config PATH] [--state PATH]  (writes a wrapper into ~/.omp/agent/extensions that calls register() with those paths).
 * Without a wrapper (omp -e this-file) paths come from the environment, as for the Claude hooks.
 * A gate that cannot run (python3 or pyyaml missing, crash, timeout) is reported as "NOT verified", never treated as a pass.
 * omp gives every handler 30s, then logs "Extension handler timed out", drops its answer and carries on: a gate slower than that would fail open without a word.
 * So done_gate.py is told to answer within STOP_WAIT_S (`wait_s`): checks that need longer keep running in a detached worker, the stop is blocked as "still running",
 * and the next stop collects the answer. The adapter's own cut-offs sit below omp's, so a hung gate is reported as NOT verified, not dropped.
 */
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { type DoneGateOptions, isEditTool, runGate } from "./gate_client.ts";

export type { DoneGateOptions };
export interface OmpOptions extends DoneGateOptions {
	stopWaitS?: number;
}

export const STOP_WAIT_S = 24;
const HANDLER_CUTOFF_MS = 28_000;

export function register(pi: ExtensionAPI, opts: OmpOptions = {}): void {
	pi.on("session_stop", async (event, ctx) => {
		const reply = await runGate(
			opts,
			"omp-stop",
			{ session_id: event.session_id, cwd: ctx.cwd, host_pid: process.pid, wait_s: opts.stopWaitS ?? STOP_WAIT_S },
			HANDLER_CUTOFF_MS,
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
		if (event.isError || !isEditTool(event.toolName)) return;
		const reply = await runGate(
			opts,
			"omp-edit",
			{ session_id: ctx.sessionManager.getSessionId(), cwd: ctx.cwd, host_pid: process.pid, tool_name: event.toolName, input: event.input },
			HANDLER_CUTOFF_MS,
		);
		if (!reply.ok) return { additionalContext: `done-gate lint could not run (${reply.error}); the edit is NOT linted.` };
		const text = reply.out?.additionalContext;
		if (typeof text === "string" && text) return { additionalContext: text };
	});
}

export default function (pi: ExtensionAPI): void {
	register(pi);
}
