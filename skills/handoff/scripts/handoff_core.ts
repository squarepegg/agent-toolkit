/**
 * handoff core: pure policy shared by the Pi and omp adapters (no harness imports, so it is unit-testable with `node --test`).
 *
 * Cost reasoning: the doc is requested as a turn in the live session, so it reads the warm prompt cache (about a tenth of the
 * input price). A side call with a fresh session id or cacheRetention "none" would re-pay the whole context at the write price.
 *
 * Triggers:
 *   - the user types a stop phrase ("stopping", "signing off", ...) -> the instruction is appended to that same message
 *   - context first crosses `threshold` tokens -> wait until the agent finishes the task, then ask the user to run /handoff once
 *   - /handoff [goal]       -> the instruction is sent as a message
 */
import { homedir } from "node:os";
import { basename, join } from "node:path";

export const DEFAULT_THRESHOLD = 120_000;

export interface HandoffState {
	crossed: boolean; // context crossed the threshold; waiting for the task to finish
	prompted: boolean; // the user has been asked (or the doc was requested) this session; never ask twice
}

export const newState = (): HandoffState => ({ crossed: false, prompted: false });

const STOP = /^\s*(stopping|stop for now|stopping for now|wrapping up|signing off|done for (today|now|the day)|calling it)[\s.!]*$/i;
export const isStopPhrase = (text: string): boolean => STOP.test(text);

export function thresholdFrom(env: Record<string, string | undefined>): number {
	const n = Number(env.HANDOFF_TOKENS);
	return Number.isFinite(n) && n > 0 ? n : DEFAULT_THRESHOLD;
}

export function handoffPath(env: Record<string, string | undefined>, cwd: string, now: Date): string {
	const dir = env.HANDOFF_DIR || join(homedir(), ".handoffs");
	const stamp = now.toISOString().replace(/[:.]/g, "-");
	return join(dir, basename(cwd) || "root", `${stamp}.md`);
}

export function instruction(path: string, goal?: string): string {
	return [
		`Write a handoff document to ${path} (create the directory) so a fresh session can continue without this conversation. Use the write tool; no other tool calls.`,
		"Sections, each short: Goal; State (done / in progress / not started); Decisions and why; Files touched or central (paths); Dead ends (what failed and why); Open questions; Next steps (ordered, first one concrete); How to verify.",
		"Facts only from this conversation; mark anything unverified. No secrets. Under one page.",
		goal ? `Next session's goal: ${goal}` : "",
		`When written, reply with only the path.`,
	]
		.filter(Boolean)
		.join("\n");
}

/** After each turn: remember that the threshold was crossed. Returns true when this call set the flag. */
export function onTurnEnd(s: HandoffState, tokens: number | null | undefined, threshold: number): boolean {
	if (s.crossed || s.prompted || tokens == null || tokens < threshold) return false;
	s.crossed = true;
	return true;
}

/** When the agent has finished all work: the one-time prompt, or undefined. */
export function onAgentEnd(s: HandoffState, tokens: number | null | undefined): string | undefined {
	if (!s.crossed || s.prompted) return undefined;
	s.prompted = true;
	s.crossed = false;
	const k = tokens == null ? "" : ` (~${Math.round(tokens / 1000)}K tokens)`;
	return `Context is large${k}. Task finished: run /handoff to write a handoff doc, then start a fresh session from it.`;
}

/** User input: the text to send instead, or undefined to leave it alone. Marks the session as handled. */
export function onInput(s: HandoffState, text: string, path: string): string | undefined {
	if (!isStopPhrase(text)) return undefined;
	s.prompted = true;
	s.crossed = false;
	return `${text.trim()}\n\n${instruction(path)}`;
}

/** /handoff [goal] */
export function onCommand(s: HandoffState, args: string, path: string): string {
	s.prompted = true;
	s.crossed = false;
	return instruction(path, args.trim() || undefined);
}
