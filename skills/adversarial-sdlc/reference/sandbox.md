# Sandbox, backends and Docker operations

Moved out of SKILL.md. Read when a role exits 97, when choosing a backend, or when tuning Docker.

## Isolation (what each role can reach)

Every role runs in a fresh copy that holds only its inputs, inside an OS sandbox
(`scripts/sandbox.sh`, required by default; backends below):
- writes go only to that copy;
- reads are limited to what is listed (Docker: only the mounts; `sandbox-exec`: an allowlist under
  `$HOME` and temp);
- every process gets a private Gradle home, pi agent dir and temp dir;
- the real project, `.sdlc/`, other workspaces and agent transcripts are denied.

Only the listed outputs are imported back. Main code must stay inside `GATE_MAIN_PACKAGES`.

| role | gets | output kept |
|---|---|---|
| spec | requirements, existing code | `spec.md` |
| tests | SPEC.md, build skeleton | test files, inventory, notes, test-only dependency list (stubs are checked, then discarded) |
| design / judge | SPEC.md (+ code) / candidates | candidates; `scores.json` + `decision.md` (validated) |
| build | spec, locked tests, last gate report, findings, own notes | main paths, notes, disputes |
| attack | SPEC.md, code, tests | `findings.json` (schema-checked) and repro files |
| referee | SPEC.md, each reproduced test and its failure | a verdict per finding; only `valid` repros are locked |
| plant | SPEC.md, code | planted bugs (never shown to an attacker) |

The authoritative gate runs on a snapshot, sandboxed. Attacker repros run sandboxed, in throwaway
copies. Everything except the main paths and docs is locked.

### Backends

| | |
|---|---|
| `SDLC_SANDBOX_BACKEND` | `docker`, `sandbox-exec` or `auto` (default: `docker` if usable, else `sandbox-exec`). `docker` never falls back: if Docker is unusable, `SDLC_SANDBOX=required` exits 97 |
| `SDLC_SANDBOX` | `required` (default), `auto` (warn, run unsandboxed), `off`. Unchanged |
| probe | `scripts/sandbox.sh --probe` prints `docker`, `sandbox-exec`, `inherited` or `none`. It is recorded per role in `roles.jsonl` and in each gate report, with the image IDs on Docker |

Docker setup, once: `scripts/docker/build.sh`. It builds `sdlc-gate`, `sdlc-role` and
`sdlc-egress`, records their IDs in `~/.cache/sdlc-docker/images.env`, and warms the read-only
Gradle cache volume `sdlc-gradle-ro`. Rebuilding changes the image IDs, hence `harness_sha`, which
invalidates harness-bound records (by design). `sdlc.sh` refills the cache (`scripts/docker/warmup.sh`)
from locked build files around the `tests` phase. Gate steps are offline.

Threat model: roles and code under test are adversaries. The human, the orchestrator, Docker, the
images and the model gateway are trusted. A malicious operator (that would need CI as the authority) and kernel or VM escapes (`runc`) are out of scope.

A container gets:
- only the mounts listed for the call, at the same paths, plus the skill directory read-only,
  `SDLC_SANDBOX_READ` read-only, and for model roles `SDLC_PI_EXTENSIONS` read-only;
- a read-only root filesystem, tmpfs home and temp, no capabilities, `no-new-privileges`, the host
  UID, and memory, CPU and pid limits;
- no credentials (no `auth.json`) and an environment allowlist;
- `--net local` or `none`: no network. `--net all`: an internal network whose only exit is the egress
  proxy, which forwards to the gateway only. On Docker, roles always get `all`
  (`SDLC_SANDBOX_NET_ROLES` is ignored; `roles.jsonl` records `sandbox_net`).

Operational notes:
- Docker Desktop shares `/Users`, `/Volumes`, `/private`, `/tmp` and `/var/folders`. Colima shares
  only `~`: set `TMPDIR` under `~`. An unshared path is detected, and the run stops with exit 97
  ("mount not shared with the Docker VM").
- Give the Docker VM at least 10 GB of memory. Tune with `SDLC_DOCKER_MEMORY` (4g),
  `SDLC_DOCKER_CPUS` (4) and `SDLC_DOCKER_PIDS`. The other knobs (`SDLC_DOCKER_IMAGE_*`,
  `SDLC_DOCKER_PASSENV`, `SDLC_EGRESS_ALLOW`, `SDLC_EGRESS_UPSTREAM`, `SDLC_DOCKER_HOST_ALIAS`,
  `SDLC_DOCKER_STATE`) are in `README.md`.
- Docker Desktop needs a paid subscription above 250 employees or $10M revenue. Colima and OrbStack
  use the same `docker` CLI.
- The model gateway is `SDLC_GATEWAY_URL` (`http://host:port`, default `http://localhost:8080`). Inside
  role containers it is set to the egress proxy's address, also under each name in `SDLC_GATEWAY_ENV`
  (space-separated), for provider extensions that read the URL from a differently named variable.

