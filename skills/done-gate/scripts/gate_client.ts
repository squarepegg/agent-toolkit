/**
 * Shared by the omp and Pi extensions: runs done_gate.py in one of its extension modes (`omp-stop` / `omp-edit`, JSON in on stdin, JSON out on stdout).
 * All policy lives in done_gate.py; adapters only translate their host's events and results. A gate that cannot run is returned as `{ ok: false }`,
 * which adapters must surface as "NOT verified", never treat as a pass.
 */
import { spawn } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export interface DoneGateOptions {
	python?: string;
	script?: string;
	config?: string;
	state?: string;
}

export type Reply = { ok: true; out: Record<string, unknown> | null } | { ok: false; error: string };

export const STOP_TIMEOUT_MS = 600_000;
export const EDIT_TIMEOUT_MS = 90_000;
const EDIT_TOOLS: Record<string, true> = { edit: true, write: true, ast_edit: true };

export const isEditTool = (name: string): boolean => Object.hasOwn(EDIT_TOOLS, name);

export function runGate(opts: DoneGateOptions, mode: string, payload: unknown, timeoutMs: number, signal?: AbortSignal): Promise<Reply> {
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
