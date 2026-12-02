/** handoff for omp: thin adapter over handoff_core.ts. Install: python3 install.py --harness omp (a wrapper in ~/.omp/agent/extensions). */
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import * as core from "./handoff_core.ts";

export function register(pi: ExtensionAPI): void {
	const states = new Map<string, core.HandoffState>();
	const state = (id: string) => states.get(id) ?? (states.set(id, core.newState()), states.get(id)!);
	const threshold = core.thresholdFrom(process.env);

	pi.on("input", (event, ctx) => {
		// omp: programmatic sendUserMessage does not emit "input", so our own /handoff message cannot loop. A replacement is `{ text }`.
		const text = core.onInput(state(ctx.sessionManager.getSessionId()), event.text, core.handoffPath(process.env, ctx.cwd, new Date()));
		if (text) return { text };
	});

	pi.on("turn_end", (_event, ctx) => {
		core.onTurnEnd(state(ctx.sessionManager.getSessionId()), ctx.getContextUsage()?.tokens, threshold);
	});

	pi.on("agent_end", (_event, ctx) => {
		const msg = core.onAgentEnd(state(ctx.sessionManager.getSessionId()), ctx.getContextUsage()?.tokens);
		if (msg && ctx.hasUI) ctx.ui.notify(msg, "info");
	});

	pi.registerCommand("handoff", {
		description: "Write a handoff doc (warm cache) for a fresh session: /handoff [goal of next session]",
		handler: async (args, ctx) => {
			pi.sendUserMessage(core.onCommand(state(ctx.sessionManager.getSessionId()), args, core.handoffPath(process.env, ctx.cwd, new Date())));
		},
	});
}

export default function (pi: ExtensionAPI): void {
	register(pi);
}
