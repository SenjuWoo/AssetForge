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

`brief` answers, in under 8 KB: the tool `state` (`READY`, `DEGRADED`, `BLOCKED`), the project folder (or that there is none), which providers are ready and which are missing (ids; `doctor --json` names each fix), every recipe in one line (`id`, title; `needs` only when something it uses is missing here), the command names, the export targets, the `engines` list (Unreal 5.9, Unity 6, Godot 4 with each live-MCP route), the exit codes, the workflow, and `next` — the first command to run. It replaces reading `doctor` + `capabilities` + `providers` + `recipes` at the start of every session; those commands still exist.

## Output size and shape

- JSON is compact when stdout is not a terminal (agents, pipes, files) and indented at a terminal; `ASSETFORGE_PRETTY=1` forces indentation, `ASSETFORGE_PRETTY=0` compaction.
- Listings stay under 8 KB by default and take `--full` for everything: `doctor` (checks plus provider ids; `--full` adds every provider record), `capabilities` (one row per capability plus command names; `--full` adds notes and every command's flags), `providers` (id, version, path or reason; `--full` adds capabilities and details), `recipes --json` (one row per recipe; `--full` gives every contract), `blender-skills` (name, version, one-line summary; `--full` gives every record). A test asserts the ceiling, including on a machine where every optional tool is missing.
- An error under `--json` is one envelope on stdout with stderr empty: `{"schema": 1, "error": {"message", "code", "kind", "hint"?}, "fix": "...", "next": "<exact command>"}`. A usage error exits `2` and its `next` is that sub-command's `--help` (or the closest command to a mistyped one).

Provider detection probes about a dozen tools and mostly waits on their `--version` answers. The discovery commands (`brief`, `capabilities`, `providers`) reuse the result for two minutes, keyed on the environment detection reads (PATH, tool roots, `*_ROOT` variables, the project file). `--refresh` re-detects; `doctor` and recipe runs always detect fresh, so a tool installed a minute ago is never hidden from the command that matters.

`recipes --search "<words>"` filters recipes by every word appearing in the id, title, description, steps or params; `recipes --json` prints one row per recipe (id, title, input kind); `--compact` adds the parameter names; `--full` prints every contract. `recipes show <id>` is one full contract.

## Look, judge, or write it yourself

```text
assetforge look <asset|job|file ...> --json        pictures of any result; the paths are in the answer
assetforge review --json                           every asset with an open look or listen check
assetforge review <asset> --verdict pass --by "<model or person>" --note "what was seen" --json
assetforge run blender-script --input script=FILE.py [--input model=FILE] --json
```

A run that ends with `*-VISUAL` or `*-LISTEN` `NOT_TESTED` is waiting for judgement, and you may give it if you opened the pictures: `look` first, `review` second. Judge against the request, not against AssetForge's defaults. A model is shown from every side, since a picture that matches proves one side only; the answer to `review` names the sides nobody drew (`warnings`), and a `MESH-SIDES` WARNING names the side to open. When no recipe fits, `blender-script` runs your own Blender Python with the same records, checks and export ([RECIPES.md](RECIPES.md#blender-script)).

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

A job that waits for the GPU says so: `waiting` in the record and the compact view names the job that holds the lock. `ASSETFORGE_GPU_LOCK=<file>` gives a second card its own lock.

`status --wait` exits `0` while the job is still running (`"done": false` in the answer) and with the job's exit code once it finishes, so a script can poll in a loop without parsing. Liveness is judged only for jobs recorded on the current host: a pid means nothing from another machine. When the worker is gone and the record never finished, `status` closes it as `FAILED` and names why ("worker process N exited without finishing the job"), instead of leaving it `RUNNING` forever. `cancel` on a finished job reports its state; on a job whose worker this machine cannot reach it says so rather than pretending.

## MCP server

```text
assetforge mcp                    serve on stdio
assetforge mcp --print-config     host registration snippets (generic JSON, Codex, Claude Code, Antigravity, Hermes, Grok, Kimi)
assetforge engines --print-config the same for each engine's live MCP (Unreal 5.9 built-in, UnrealClaude for 5.7, Unity's own CLI, Unity-MCP, godot-mcp)
python forge_mcp.py               the same server, for hosts that register a file (source checkout)
python forge_mcp.py --check       self-check without a host
```

`--print-config` names a command a stdio host can spawn without a shell: `assetforge` on POSIX, and the interpreter running the command (`python -m assetforge mcp`) on Windows, where the PATH launcher is a `.cmd` shim and cannot be the spawned program.

Standard library only, like the rest of AssetForge: the server speaks JSON-RPC over stdio and shells out to the CLI, so a tool call, a terminal command and a script all run identical code with identical exit codes. Both protocol eras are served: modern clients (2026-07-28: stateless, `server/discover`, `protocolVersion` in each request's `_meta`, `resultType: "complete"` answers) and legacy clients (`initialize` handshake, 2024-11-05 to 2025-11-25). Requests run on a thread pool, so a recipe taking minutes does not block a `ping`; at EOF the server drains in-flight calls before exiting.

Tools (all prefixed `assetforge_` by hosts):

| Tool | Does |
|---|---|
| `brief` | The cold-start document above. Call first. |
| `plan` | Route a plain-language request to fitting recipes and commands. |
| `probe` | Inspect a file/folder; names the recipes that fit. |
| `recipe` | No args: every recipe in one line. `id`: one full contract. `search`: word filter. |
| `run_recipe` | Start a recipe detached and wait up to `wait_s` (default 20; keep it under your host's own tool timeout). Returns the compact job view; poll `job` after. |
| `job` | A job's compact view. `wait_s` polls, `tail` adds log lines. No id = latest job. |
| `cancel` | Stop a running job and its tool tree. |
| `look` | See a result: an asset, a job, a file or several, returned as images (model views from every side, wireframe, animation strips, waveform and spectrogram, clip frames). `reference` lays a picture beside the side it shows. `audio=true` returns the sound itself. |
| `review` | Without a verdict: what still needs a look or a listen. With `verdict`, `by` and `note`: record it. |
| `blender_script` | Run Blender Python you write as a tracked job (`code` or `path`, `args`, `model`). An error returns the traceback. Marked destructive, so a host can ask first; `ASSETFORGE_ALLOW_SCRIPTS=0` removes the ability. |
| `validate` / `export` | Typed forms of the CLI commands. `open_looks` in the result lists what nobody has judged. |
| `doctor` / `capabilities` | Health by cause; the command list (full listing with `full=true`). |
| `engines` | Installed game engines (Unreal 5.9, Unity 6, Godot 4) and their live-MCP routes; `print_config=true` returns the per-agent registration snippets. Read-only: registers nothing. |
| `run` | Escape hatch: any CLI command by argv. Results carry `ok` and `exit_code`; exit 5 means the work finished but a check failed. |

Every tool takes an optional `project` (the folder with `assetforge.json`); without it, `ASSETFORGE_PROJECT` is used, else the folder the server started in. `run_recipe` with a named `project` initialises that folder when it is not a project yet. A still-running job after `wait_s` is a successful call with a running answer, not an error.

`assetforge gimp-mcp` remains the separate GIMP server; `mcp-server` in `capabilities` reports both.
