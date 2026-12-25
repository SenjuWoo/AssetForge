# Architecture

AssetForge is a small orchestration core with optional adapters. The core must start, inspect configuration and pass its tests without Blender, Node, CUDA, ComfyUI or network access.

## Layers

| Layer | Module | Responsibility |
| --- | --- | --- |
| CLI | `src/assetforge/cli.py` | Argument parsing, stable exit codes, human/JSON output. No business logic beyond validation and routing. |
| Projects | `src/assetforge/store.py` | Project records, asset manifests, job records, relative-path resolution. |
| Recipes | `src/assetforge/recipes.py` | Loads declarative JSON recipes and resolves typed parameters. Recipes may only name implemented steps. |
| Runner | `src/assetforge/runner.py` + `src/assetforge/steps/` | Executes steps against project-owned inputs, records evidence, finalizes every job. Step handlers live in `steps/` (one module per domain); `runner.py` keeps the tables and `execute()`. |
| Jobs | `src/assetforge/jobs.py` | Detached runs: spawn a worker process per job, poll/cancel it, reconcile records whose worker died. Reads and writes the same job records as the runner. |
| Agent surface | `src/assetforge/mcp.py`, `forge_mcp.py` | The stdio MCP server (both protocol eras) over the CLI, plus the `brief` cold-start document in `cli.py`. Pictures and sound come back as MCP content. |
| Judgement | `src/assetforge/look.py`, `src/assetforge/review.py` | `look` draws any result as pictures (Blender worker `data/blender/look.py`, FFmpeg, Pillow) and notes which sides it drew. `review` lays a recorded verdict over the open look and listen checks. |
| Every side | `src/assetforge/sides.py` | `MESH-SIDES`: calls eyeproof when it is installed and turns its suspects into warnings. AssetForge has no detector of its own. |
| Own scripts | `src/assetforge/steps/script.py`, `data/blender/run_script.py` | The `blender-script` recipe: the caller's Python inside a job. |
| Container | `src/assetforge/glb.py` | GLB parsing, statistics, structural checks. No third-party dependency. |
| Images | `src/assetforge/images.py` | Pillow operations with a clear error when Pillow is absent. |
| Providers | `src/assetforge/providers.py` | Read-only detection of external tools and owner folders. |
| Adapters | `src/assetforge/adapters.py` | Argument-list construction and output verification for Blender, comfy-forge, img2threejs and teardown; `comfybackend.py` reaches or starts comfy-forge's ComfyUI; `audio.py` and `audio_worker.py` run the audio runtimes. |
| Validation | `src/assetforge/official.py`, `src/assetforge/exporters.py` | Optional Khronos validation and export packaging. |
| Schemas | `schemas/*.json` | Versioned public contracts. |

## Data flow

```text
CLI input
  -> recipe resolution and typed parameters
  -> project.create_asset()
  -> inputs copied into assets/<id>/inputs/
  -> Job.create() with original source provenance
  -> step handlers use project-owned copies
  -> artifacts recorded with project-relative paths
  -> manifest primary artifact selected explicitly
  -> validate/export consume only resolved artifact paths
```

## Manifest contract

`asset.json` schema version 1 keeps:

- identity: `id`, `name`, `status` (`INCOMPLETE`, `COMPLETE`, `FAILED`), timestamps;
- `source`: recipe id and resolved parameters;
- `inputs`: copied paths, kind, size and SHA-256;
- `artifacts`: relative path, role, media type, size and SHA-256;
- `primary`: the declared deliverable, for example `{"mesh": "assets/.../outputs/model-optimized.glb"}`;
- `exports`: target, output folder, status and timestamp;
- `validation`: flattened checks;
- `provenance`: tool versions and seed;
- `license`: user-supplied by default.

No binary payload is embedded in JSON. Original input locations are recorded only in the job's `sources` object, which is local execution history, not the portable asset manifest.

## Path safety

`Asset.resolve_artifact()` accepts only project-relative paths, resolves symlinks, rejects absolute paths, rejects `../` escapes and rejects missing files. Validation records a failed check for a rejected path; export refuses to run with an unresolved primary artifact.

## Job lifecycle

```text
RUNNING -> SUCCEEDED
        -> FAILED
        -> CANCELLED (`assetforge cancel`)
```

Every handler result becomes a step record with `OK`, `FAIL`, `SKIP` and an outcome of `PASS`, `WARNING`, `FAIL` or `NOT_TESTED`.

The runner creates the job before copying inputs. A copy failure is therefore captured as a failed job and marks the asset `FAILED`; it cannot leave an asset with no job or a job stuck in `RUNNING`.

The runner catches:

- `RunFailed` and `ProviderMissing`;
- `StoreError`, `RecipeError`, `ImageError`, `AdapterError`, `GlbError`, `OSError`;
- any other ordinary exception, which is converted to a failed job with the exception type and message.

Subprocess timeouts, non-zero exits and missing output files are adapter errors. A failed step marks the job `FAILED` before the CLI returns. No normal failure leaves a job in `RUNNING`.

## Validation taxonomy

| Result | Meaning |
| --- | --- |
| `PASS` | The check ran and found no defect. |
| `WARNING` | The check ran and found a quality risk. |
| `FAIL` | The check ran and found a blocking defect. |
| `NOT_TESTED` | The check did not run: an optional provider is missing, engine import was not performed, or nobody has looked or listened yet. |

Structural validation, Khronos conformance and visual/engine approval are separate. A passing file check is never reported as engine compatibility.

## Export contract

The exporter:

1. validates every mesh and image artifact;
2. resolves the manifest's primary mesh, with a deterministic label fallback for older manifests;
3. applies the target profile's budgets (a published engine limit where the profile says so, otherwise project policy);
4. copies the primary GLB or, for texture-only assets, the image deliverables, and writes the packaged copy differently where the profile says the engine reads it differently (`normal_map`, `packed_mask`, `collision`, `gltf`); the asset's own files never change;
5. writes `export.json` and `IMPORT.md`;
6. records the export in the asset manifest;
7. reports `ENGINE-IMPORT: NOT_TESTED`.

Built-in profiles are JSON files in `src/assetforge/data/profiles/`. A project adds or overrides targets with its own `profiles/<name>.json`; `"extends": "godot"` starts from a built-in one and names only what differs. A new target needs a profile, not a new branch in the core.

## Extension points

- **New recipe:** JSON file naming only existing steps, plus implementation in `runner.HANDLERS` (the handler itself goes in the matching `steps/` module).
- **New provider:** detection in `providers.py`, an adapter with argument-list execution and output verification, and capability reporting.
- **New exporter:** profile JSON plus, only when needed, target-specific validation.
- **New artifact type:** media-type mapping in `store.py` and a validator.
- **New MCP tool:** an entry in `mcp.TOOLS` that calls the CLI; never a second implementation.
- **A limit:** only for a format, engine or arithmetic reason, with the reason beside it; anything else is a default the caller can change (`DECISIONS.md`).
