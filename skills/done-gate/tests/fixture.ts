/** Shared by the extension tests: a non-repo work dir holding one real git repo `proj`, a gates.yaml for it, and a state dir. */
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const sh = (cwd: string, ...argv: string[]) => execFileSync(argv[0], argv.slice(1), { cwd, stdio: "pipe" });

export function makeFixture(prefix: string, maxBlocks = 3) {
	const work = realpathSync(mkdtempSync(join(tmpdir(), prefix)));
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
			`max_blocks: ${maxBlocks}`,
			"repos:",
			"  proj:",
			"    checks:",
			"      - {name: flag, cmd: [test, -f, ok.flag]}",
			"    lint:",
			'      - {glob: "*.py", cmd: [python3, -m, py_compile, "{file}"]}',
			"",
		].join("\n"),
	);
	return { work, repo, config, state: join(work, "state") };
}
