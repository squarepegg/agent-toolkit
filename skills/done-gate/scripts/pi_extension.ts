/**
 * done-gate for Pi (earendil-works/pi): the same gate as omp_extension.ts on Pi's events. Pi ignores the `hooks` key of Claude settings.
 * All policy lives in done_gate.py `omp-stop` / `omp-edit` (the extension-host modes shared with omp); this file only moves JSON.
 *   agent_before_settle -> done_gate.py omp-stop   a failing check or a stand-down notice is appended as a visible custom message and one more turn is requested
 *   tool_result         -> done_gate.py omp-edit   after edit/write: records the repo, appends lint failures to the tool result the model sees
 * A failing check blocks again on every re-settle until the gate's own budget is spent; a stand-down notice is announced once per failing tree (done_gate.py
 * remembers). Pi has no "stop hook already active" flag, so the adapter remembers per session that it asked for a continuation, only to avoid
 * repeating "could not run"; a new user input clears it.
 * Aborted and errored runs are not gated. Install: python3 install.py --harness pi [--config PATH] [--state PATH] (a wrapper in ~/.pi/agent/extensions).
 * A gate that cannot run (python3 or pyyaml missing, crash, timeout) is reported as "NOT verified", never treated as a pass.
 */
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { type DoneGateOptions, EDIT_TIMEOUT_MS, isEditTool, runGate, STOP_TIMEOUT_MS } from "./gate_client.ts";

export type { DoneGateOptions };

export function register(pi: ExtensionAPI, opts: DoneGateOptions = {}): void {
	const asked = new Set<string>(); // sessions where the previous settle requested a continuation

	pi.on("input", (_event, ctx) => {
		asked.delete(ctx.sessionManager.getSessionId());
	});

	pi.on("agent_before_settle", async (event, ctx) => {
		if (event.outcome !== "completed") return;
		const sid = ctx.sessionManager.getSessionId();
		const active = asked.has(sid);
		const reply = await runGate(opts, "omp-stop", { session_id: sid, cwd: ctx.cwd, host_pid: process.pid }, STOP_TIMEOUT_MS, ctx.signal);
		let text: string | undefined;
		if (!reply.ok) {
			if (!active && reply.error !== "aborted") text = `done-gate could not run (${reply.error}). Work is NOT verified: say so to the user.`;
		} else if (reply.out?.decision === "block") {
			text = String(reply.out.reason ?? "done-gate: checks failed");
		} else if (reply.out?.continue) {
			text = String(reply.out.additionalContext ?? "");
		}
		if (!text) {
			asked.delete(sid);
			return;
		}
		asked.add(sid);
		return { entries: [...event.entries, { type: "custom_message", customType: "done-gate", content: text, display: true }], continue: true };
	});

	pi.on("tool_result", async (event, ctx) => {
		if (event.isError || !isEditTool(event.toolName)) return;
		const reply = await runGate(
			opts,
			"omp-edit",
			{ session_id: ctx.sessionManager.getSessionId(), cwd: ctx.cwd, host_pid: process.pid, tool_name: event.toolName, input: event.input },
			EDIT_TIMEOUT_MS,
			ctx.signal,
		);
		if (!reply.ok && reply.error === "aborted") return;
		const text = reply.ok ? reply.out?.additionalContext : `done-gate lint could not run (${reply.error}); the edit is NOT linted.`;
		if (typeof text === "string" && text) return { content: [...event.content, { type: "text", text: `\n\n${text}` }] };
	});
}

export default function (pi: ExtensionAPI): void {
	register(pi);
}
