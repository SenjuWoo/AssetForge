# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.21.2
Commit: 350f786
Date: 2026-12-12
Assessor: owner session, from this release's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:python -m unittest discover -s tests on the 0.21.0 tree exit=0 (712 OK, 5 skipped, 304s); `assetforge verify --json` (full) 20 checks, failures [] in 429s. run: detached image-prep in a scratch project QUEUED -> SUCCEEDED with exit_code 0, `result.json` kept; a detached run with a missing input refused at preflight (exit 2, no job queued); cancel of a rewritten RUNNING record killed the spawned child and landed CANCELLED. MCP over real stdio: legacy initialize echoed 2025-06-18, modern server/discover answered 2026-07-28 with resultType complete, an unsupported version answered -32022, brief returned READY with 45 recipes, run_recipe finished a real image-prep (SUCCEEDED, exit 0) and ping answered behind it. `forge_mcp.py --check` ok with 12 tools and 38 commands. NOT_TESTED: a real SDK client (only raw JSON-RPC drives), a kill during a real Blender step, cross-host jobs. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: baked organic GLB rendered in Cycles reads as a textured flesh tone with a glossier rim and fine bump, no black patches or seams; silhouette overlay aligned with the reference outline. The 8.5/10 operator verdict that set the organic bar was for a hand-run pipeline this release packages; no asset built with `organic-hero` itself has been scored. Subsurface and sheen have no glTF map. Light clay previews sit near the top of the exposure range. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: GLB-017 FAILs on wrong row counts, name/weight mismatches and bad weight-key counts, WARNs on unnamed, empty and undriven morphs (tests); genus welds UV-seam splits (24-vertex cube genus 0) and is capped before reading indices (bounded-scan test kept green); bad masks, duplicate masks, one-row profiles, bad expect_genus and bake sizes refused before Blender; Blender children never see the user extensions folder (site-packages unchanged after every run). Agent surface: a dead worker's record reconciles to FAILED with the reason (test); cancel refuses a job whose worker is on another host instead of pretending; an unsupported MCP protocol version is -32022, a legacy client asking for server/discover gets -32601; brief at 12.7 KB / ~175 ms warm, providers cached 2 minutes for discovery only (--refresh re-detects, doctor always fresh). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json (full) failures []; runner.py 3,245 -> 438 lines with the handlers in `steps/` by domain (pure move, all names re-exported, `assetforge.runner.<module>` patch targets kept; one missed function-local import in the split was caught by the full suite and fixed in the same release); MCP server in one module (`mcp.py`) behind both `assetforge mcp` and the `forge_mcp.py` launcher; ruff F/E9 clean. |
| Install, docs and packaging (a stranger can use it) | 4 | run: `scripts/build_release.py HEAD` exit 0, archive built twice identical (171 files, `forge_mcp.py` in the payload), SHA-256 f9466407...; `assetforge mcp --print-config` emits generic JSON, Codex TOML, Claude Code and Hermes snippets. Docs: new `docs/AGENT-SURFACE.md`, AGENTS/README/ROADMAP/ARCHITECTURE updated for brief, detached jobs and MCP. Hosted CI, published zip and attestation are recorded in STATE.md after the release. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite, full verify, detached lifecycle + cancel + reconcile in a scratch project, MCP driven over raw stdio in both protocol eras, release archive built twice. NOT_TESTED: the reported extension-wheel deletion (not reproduced; fix is preventive), a baked GLB rendered inside an engine, a 4096 bake on a production-size figure, morph playback in an engine, an MCP connection from a real SDK client, cancel/dead-worker behaviour on POSIX. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `organic-hero` packages the route that earned 8.5/10, but no asset made with it has been scored yet.
- SDF sculpts still need hand work for fine surface detail; noise and masks raise the floor, not the ceiling.
- Print checks are geometric: they do not slice, so overhangs and support needs are not judged.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.
- Detached jobs and the MCP server are verified on Windows and on Ubuntu CI (the 0.21.2 diag run, then the full matrix); a real SDK client's handshake and a kill during a real Blender step remain untested.

## Not checked
- Bakes at 4096 on production-size meshes, morph playback and baked materials rendered in an engine, a real MOSS stall on a busy GPU, Roblox/Unity import, a real MCP SDK client.

## Next to raise the score
- Build and score one organic hero end to end with `organic-hero`; render a baked GLB in Godot and compare with Cycles; compare print-qa against a slicer's report.
