# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.22.0
Commit: recorded in STATE.md (0.22.0 release row)
Date: 2026-12-14
Assessor: owner session, from this release's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 and Unreal 5.9 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd: full suite 729 OK / 2 skipped on the 0.22.0 tree (436.7 s, system Python 3.14.11; `test_engines` re-run 17 OK after removing one unused import); `assetforge verify --json` (full) 20 checks, failures [] (3.3 s). run: `assetforge engines --json` reports unreal 5.9.0 (`S:\Engine\UE_5.9`; ModelContextProtocol + AllToolsets installed; endpoint `http://127.0.0.1:8000/mcp`; ACP note), unity 6000.6.8f1 (`C:\Program Files\Unity\Hub\Editor\6000.6.8f1`) and godot 4.7.2; `engines --engine unreal --print-config` emits `mcpServers` JSON, Codex/Grok TOML, Claude Code CLI and Hermes YAML; `engine-check examples/assets/triangle.glb --engine unreal --json` PASS in 10.4 s (classes `MaterialInstanceConstant`, `StaticMesh`; saved `Content/AFCheck/asset/StaticMeshes/asset.uasset`; `engine_errors` []), a garbage `.glb` FAILs exit 5, Godot engine-check still PASS; MCP `assetforge_engines` over stdio returns the report and the Unreal snippets; `brief` 13,025 B with 45 recipes and `engines`. NOT_TESTED: rendering inside Unreal, a handshake against a live Unreal MCP server (no editor was open), Unity import check (batchmode `-createProject` exited 198, no Unity license). |
| Output quality (look, feel, sound, craft against the bar) | 3 | unchanged from 0.21.2: baked organic GLB rendered in Cycles reads as a textured flesh tone with a glossier rim and fine bump, no black patches or seams; silhouette overlay aligned with the reference outline. The 8.5/10 operator verdict that set the organic bar was for a hand-run pipeline this release packages; no asset built with `organic-hero` itself has been scored. Subsurface and sheen have no glTF map. Light clay previews sit near the top of the exposure range. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | new: a wrong `UNREAL_ENGINE_ROOT` or `UNITY_EXE` is reported unavailable, not bypassed; fake engine trees detect version/plugin facts without launching anything; the Unreal temp project is removed after success (tests); exit codes hold (FAIL 5, provider 4, usage 2, unknown engine 2). Prior guarantees unchanged: GLB-017, genus weld, bad masks, extension isolation, agent surface, POSIX group-kill fix. |
| Code and data health (structure, no dead or copied leftovers) | 4 | new: `engines.py` (routes, per-host snippets, payload), `data/unreal/import_check.py`, profiles `unreal.json`/`unity.json`; `providers.py` gains the two detectors (`unreal`, `unity`) and godot MCP facts; `ruff check --select F,E9 src tests` clean; `verify` full failures []. |
| Install, docs and packaging (a stranger can use it) | 4 | docs/PROVIDERS.md (Unreal, Unity, Engine MCP routes), AGENT-SURFACE (`engines` tool, print-config hosts), CAPABILITIES rows, README/ROADMAP, COMPANIONS requires "Unreal Engine 5.9 optional"/"Unity 6 optional"; release archive built twice identical from the tag and its SHA-256 recorded in STATE.md. Two AGENTS.md lines (16, 29) still show the old print-config host list and export-target list: the protected-file write approval timed out; left as-is. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite, full verify, `engine-check` on Godot and Unreal, garbage-GLB FAIL, `engines` and `--print-config`, MCP stdio `tools/call`, release build + published zip check (STATE.md). NOT_TESTED: rendering in Unreal or Godot, live Unreal MCP handshake, Unity import, a real MCP SDK client. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `organic-hero` packages the route that earned 8.5/10, but no asset made with it has been scored yet.
- SDF sculpts still need hand work for fine surface detail; noise and masks raise the floor, not the ceiling.
- Print checks are geometric: they do not slice, so overhangs and support needs are not judged.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.
- `engine-check --engine unreal` proves import (assets saved by UnrealEditor-Cmd) but not rendering, materials on screen or playback; the Unreal MCP route is documented from Epic's 5.9 docs, not handshaken against a running editor; Unity cannot be batch-launched without an activated license.

## Not checked
- Bakes at 4096 on production-size meshes, morph playback and baked materials rendered in an engine, a real MOSS stall on a busy GPU, Roblox/Unity import, a real MCP SDK client, a live Unreal MCP handshake, Unreal rendering.

## Next to raise the score
- Build and score one organic hero end to end with `organic-hero`; render a baked GLB in Godot and Unreal and compare with Cycles; handshake a real Unreal MCP client against an open editor and record the client config it generates; compare print-qa against a slicer's report.
