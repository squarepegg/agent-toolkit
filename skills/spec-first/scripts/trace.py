#!/usr/bin/env python3
"""spec-first: trace a spec to tests, and audit which of its rules are enforced by code or only asked of an agent. Stdlib only, deterministic.

  trace.py SPEC [--repo DIR] [--tests GLOB]... [--enforced-in FILE]... [--gates FILE] [--require-tags] [--strict]

Tags (start of a requirement or edge-case text). They are part of the hashed Requirements and Edge cases text, so tag before
`accept`: tagging an accepted spec changes its hash and invalidates the lock until it is accepted again.
  [always] / [never]   a rule that must hold every time, whatever the agent decides: it needs a command check that something runs
  [judgment]           the agent may vary; no audit
Audits:
  enforcement   each [always]/[never] id needs a covering `cmd` check (not manual), and that whole command (arguments included,
                as one line or as a done-gate argv list) must appear in
                a gate, CI job or hook file (searched: .github/workflows/*, .pre-commit-config.yaml, lefthook.yml, Makefile,
                package.json, .husky/*, hooks/*, plus --enforced-in FILE and --gates FILE, e.g. a done-gate config kept outside the repo)
  trace         tests cite ids with `@spec R3` or `@spec R3, E1` in a comment; with --tests GLOB (repo-relative): a cited id that is not
                in the spec is an error (stale), an R/E no test cites is a warning; a command check whose script does not exist is an error
  manual only   an R/E covered only by manual checks is a warning: no agent or gate can run it
  assumed       a decision still `(assumed)` is a warning: no human confirmed it
  --require-tags  an untagged R/E is an error (decide per rule: enforced, or judgment)
Found-in-a-file is evidence that something runs the check, not proof that it blocks anything.
Exit 0 ok, 1 errors (or warnings with --strict), 2 unreadable spec."""
import argparse, glob, os, re, shlex, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import spec as specmod

TAG = re.compile(r"^\[(always|never|judgment)\]\s*", re.I)
CITE = re.compile(r"@spec\s+((?:[RE]\d+)(?:\s*,\s*[RE]\d+)*)")
ENFORCE_GLOBS = [".github/workflows/*.yml", ".github/workflows/*.yaml", ".pre-commit-config.yaml", "lefthook.yml", "Makefile", "package.json",
                 ".husky/*", "hooks/*"]
SCRIPT_EXT = (".sh", ".py", ".js", ".ts", ".rb", ".kts", ".gradle")


def tag_of(text):
    m = TAG.match(text)
    return m.group(1).lower() if m else None


def script_token(cmd):
    """The file a command runs, for the existence check only: a token that ends in a script extension, else a relative path with a slash.
    An absolute interpreter (`/usr/bin/python3 x.py`), flags, URLs, package patterns (`./...`) and globs are not it. None if none."""
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return None
    cands = []
    for i, t in enumerate(toks):
        if t.startswith("-") or "://" in t or "..." in t or any(c in t for c in "*?["):
            continue
        t = t.split("::", 1)[0]   # a test selector (`tests/test_a.py::test_case`) names the file before `::`
        cands.append((i, t[2:] if t.startswith("./") else t))
    for i, t in cands:
        if t.endswith(SCRIPT_EXT):
            return t
    for i, t in cands:
        if "/" in t and not (i == 0 and t.startswith("/") and len(toks) > 1):
            return t
    return None


def in_text(cmd, text):
    """True if the whole command (every token, in order) appears in `text`, as a line or as a done-gate argv list (`[npm, test]`),
    and is not just the prefix of another (`make verify` vs `make verify-docs`). A leading `./` on a token does not matter."""
    try:
        toks = shlex.split(cmd)
    except ValueError:
        toks = cmd.split()
    toks = [t[2:] if t.startswith("./") else t for t in toks]
    if not toks:
        return False
    body = r"[\s,\"']+".join(r"(?:\./)?" + re.escape(t) for t in toks)
    return re.search(r"(?:^|[\s\"'=:(;&|\[,`])" + body + r"(?![\w./:-])", text) is not None   # `:` too: `npm run test:unit` is another script


def strip_comments(text):
    """Drop `# ...` (a whole line or a trailing comment after whitespace): a commented-out command is not enforcement."""
    return "\n".join(re.sub(r"(^|\s)#.*$", r"\1", line) for line in text.splitlines())


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def enforcement_files(repo, extra):
    files = []
    for g in ENFORCE_GLOBS:
        files += sorted(glob.glob(os.path.join(repo, g)))
    files += [e for e in extra]
    seen, out = set(), []
    for f in files:
        if f not in seen and os.path.isfile(f):
            seen.add(f); out.append(f)
    return out


def cites(repo, globs):
    """-> ({id: [repo-relative files]}, scanned file count)"""
    found, scanned = {}, 0
    paths = set()
    for g in globs:
        paths |= {os.path.relpath(p, repo) for p in glob.glob(os.path.join(repo, g), recursive=True) if os.path.isfile(p)}
    for rel in sorted(paths):
        text = read_text(os.path.join(repo, rel))
        if text is None:
            continue
        scanned += 1
        for m in CITE.finditer(text):
            for i in re.split(r"\s*,\s*", m.group(1)):
                found.setdefault(i, [])
                if rel not in found[i]:
                    found[i].append(rel)
    return found, scanned


def audit(sp, repo, tests, enforced_in, require_tags):
    errs, warns, info = [], [], []
    errs += ["spec: %s" % e for e in sp["errors"]]   # a malformed rule must not vanish from the audit
    rules = {**sp["requirements"], **sp["edges"]}
    order = sorted(rules, key=specmod.idkey)
    by_id = {}
    for c in sp["checks"]:
        for i in c["covers"]:
            by_id.setdefault(i, []).append(c)
    files = enforcement_files(repo, enforced_in)
    texts = {f: strip_comments(read_text(f) or "") for f in files}
    mandatory = judgment = untagged = 0
    for i in order:
        t = tag_of(rules[i])
        covering = by_id.get(i, [])
        cmds = [c for c in covering if c["kind"] == "cmd"]
        if t in ("always", "never"):
            mandatory += 1
            if not cmds:
                errs.append("%s [%s]: no command check covers it (a manual check or prose is a request to the agent, not enforcement)" % (i, t))
            else:
                hits = []
                for c in cmds:
                    hits += [(c["id"], os.path.relpath(f, repo) if f.startswith(repo) else f) for f, tx in texts.items() if in_text(c["cmd"], " ".join(tx.split()))]
                if hits:
                    info.append("%s [%s]: %s found in %s" % (i, t, hits[0][0], hits[0][1]))
                else:
                    errs.append("%s [%s]: %s is not found in any gate, CI job or hook searched (%d files); it runs only when someone remembers"
                                % (i, t, ", ".join(c["id"] for c in cmds), len(files)))
        elif t == "judgment":
            judgment += 1
        else:
            untagged += 1
            if require_tags:
                errs.append("%s: untagged; mark it [always], [never] or [judgment]" % i)
        if covering and not cmds:
            warns.append("%s: covered only by manual checks (%s); no agent or gate can run it" % (i, ", ".join(c["id"] for c in covering)))
    for c in sp["checks"]:
        if c["kind"] == "cmd":
            tok = script_token(c["cmd"])
            if tok and not os.path.exists(os.path.join(repo, tok)) and not tok.startswith(("/", "~", "$")):
                errs.append("%s: command names %s, which does not exist in the repo" % (c["id"], tok))
    cited = {}
    if tests:
        cited, scanned = cites(repo, tests)
        if not scanned:
            errs.append("--tests matched no readable file")
        for i in sorted(cited, key=specmod.idkey):
            if i not in rules:
                errs.append("%s: cited in %s but not in the spec (stale)" % (i, ", ".join(cited[i])))
        for i in order:
            if i not in cited:
                warns.append("%s: no test cites it (@spec %s)" % (i, i))
    for d in sp["decisions"]:
        if d["tag"] == "assumed":
            warns.append("%s (assumed): no human confirmed it: %s" % (d["id"], d["text"]))
    summary = "%d rules: %d mandatory, %d judgment, %d untagged; %d checks; %d enforcement files searched" % (
        len(order), mandatory, judgment, untagged, len(sp["checks"]), len(files))
    return errs, warns, info, summary


def main(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("spec"); p.add_argument("--repo", default="."); p.add_argument("--tests", action="append", default=[])
    p.add_argument("--enforced-in", action="append", default=[]); p.add_argument("--gates", action="append", default=[])
    p.add_argument("--require-tags", action="store_true"); p.add_argument("--strict", action="store_true")
    a = p.parse_args(argv)
    try:
        sp = specmod.parse(a.spec)
    except specmod.SpecError as e:
        print(e, file=sys.stderr); return 2
    repo = os.path.realpath(a.repo)
    errs, warns, info, summary = audit(sp, repo, a.tests, a.enforced_in + a.gates, a.require_tags)
    print(summary)
    for l in info:
        print("ok     ", l)
    for l in warns:
        print("warn   ", l)
    for l in errs:
        print("ERROR  ", l)
    return 1 if errs or (a.strict and warns) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
