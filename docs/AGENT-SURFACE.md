# Agent surface: brief, detached jobs, MCP

AssetForge is AI-first on three doors that all run the same code: the CLI, background jobs, and an MCP server. This page is the contract between them.

## Cold start: `brief`

```text
assetforge brief --json
assetforge verify --quick --json
assetforge doctor --json        (only when brief says something is wrong)
assetforge probe <file> --json  (when you already have a file)
assetforge plan "<plain-language goal>"
```

`brief` answers, in about 13 KB: the tool `state` (`READY`, `DEGRADED`, `BLOCKED`), the project folder (or that there is none), which providers are ready and which are missing (with the reason), every recipe in one line (`id`, title, input kind, whether it can run here and what it needs), every command with its help, the export targets, the `engines` list (Unreal 5.9, Unity 6, Godot 4 with each live-MCP route), the exit codes, the workflow, and `next` — the first command to run. It replaces reading `doctor` + `capabilities` + `providers` + `recipes` (about 183 KB) at the start of every session; those commands still exist for full detail.

Provider detection probes about a dozen tools and mostly waits on their `--version` answers. The discovery commands (`brief`, `capabilities`, `providers`) reuse the result for two minutes, keyed on the environment detection reads (PATH, tool roots, `*_ROOT` variables, the project file). `--refresh` re-detects; `doctor` and recipe runs always detect fresh, so a tool installed a minute ago is never hidden from the command that matters.

`recipes --search "<words>"` filters recipes by every word appearing in the id, title, description, steps or params; `--compact` prints one line per recipe (with params) instead of the full JSON. `recipes show <id>` stays the full contract.

## Detached jobs

A recipe run can take far longer than any caller can block (a Blender render, an image generation, a voice batch). `run --detach` fails fast on bad inputs, params or missing providers with the usual exit codes, then writes a `QUEUED` job record, starts a worker process for it and returns the job id at once:

```text
assetforge run mesh-gameready --input model.glb --detach --json
assetforge status <job> --wait 30 --json      poll; exits with the job's exit code once finished
assetforge status <job> --summary --json      compact view (current step, outcomes, counts, outputs, next)
assetforge status <job> --tail 20 --json      plus the last run-log lines
assetforge jobs --active --json               what is running now
assetforge cancel <job> --json                stop it and every tool it started
```

The record (`<project>/.assetforge/jobs/<id>/job.json`, schema `schemas/job.schema.json`) carries `status` (`QUEUED` → `RUNNING` → `SUCCEEDED`/`FAILED`/`CANCELLED`), the worker `pid` and `host`, the `current` step (set before a step starts, so a poll can see where a long step is), each step's outcome, and `exit_code` — what the worker process returned. The worker's own `--json` answer lands in `result.json` beside the record, its stderr in `worker.log`. Foreground `run --json` keeps its historic shape and gains a `summary` key with the same compact view.

`status --wait` exits `0` while the job is still running (`"done": false` in the answer) and with the job's exit code once it finishes, so a script can poll in a loop without parsing. Liveness is judged only for jobs recorded on the current host: a pid means nothing from another machine. When the worker is gone and the record never finished, `status` closes it as `FAILED` and names why ("worker process N exited without finishing the job"), instead of leaving it `RUNNING` forever. `cancel` on a finished job reports its state; on a job whose worker this machine cannot reach it says so rather than pretending.

## MCP server

```text
assetforge mcp                    serve on stdio
assetforge mcp --print-config     host registration snippets (generic JSON, Codex, Claude Code, Antigravity, Hermes, Grok, Kimi)
assetforge engines --print-config the same for each engine's live MCP (Unreal 5.9 built-in, Unity-MCP, godot-mcp)
python forge_mcp.py               the same server, for hosts that register a file (source checkout)
python forge_mcp.py --check       self-check without a host
```

Standard library only, like the rest of AssetForge: the server speaks JSON-RPC over stdio and shells out to the CLI, so a tool call, a terminal command and a script all run identical code with identical exit codes. Both protocol eras are served: modern clients (2026-07-28: stateless, `server/discover`, `protocolVersion` in each request's `_meta`, `resultType: "complete"` answers) and legacy clients (`initialize` handshake, 2024-11-05 to 2025-11-25). Requests run on a thread pool, so a recipe taking minutes does not block a `ping`; at EOF the server drains in-flight calls before exiting.

Tools (all prefixed `assetforge_` by hosts):

| Tool | Does |
|---|---|
| `brief` | The cold-start document above. Call first. |
| `plan` | Route a plain-language request to fitting recipes and commands. |
| `probe` | Inspect a file/folder; names the recipes that fit. |
| `recipe` | No args: every recipe in one line. `id`: one full contract. `search`: word filter. |
| `run_recipe` | Start a recipe detached and wait up to `wait_s` (default 20, max 45). Returns the compact job view; poll `job` after. |
| `job` | A job's compact view. `wait_s` polls, `tail` adds log lines. No id = latest job. |
| `cancel` | Stop a running job and its tool tree. |
| `validate` / `export` | Typed forms of the CLI commands. |
| `doctor` / `capabilities` | Health by cause; the command list (full listing with `full=true`). |
| `engines` | Installed game engines (Unreal 5.9, Unity 6, Godot 4) and their live-MCP routes; `print_config=true` returns the per-agent registration snippets. Read-only: registers nothing. |
| `run` | Escape hatch: any CLI command by argv. Results carry `ok` and `exit_code`; exit 5 means the work finished but a check failed. |

Every tool takes an optional `project` (the folder with `assetforge.json`); without it, `ASSETFORGE_PROJECT` is used, else the folder the server started in. `run_recipe` with a named `project` initialises that folder when it is not a project yet. A still-running job after `wait_s` is a successful call with a running answer, not an error.

`assetforge gimp-mcp` remains the separate GIMP server; `mcp-server` in `capabilities` reports both.
