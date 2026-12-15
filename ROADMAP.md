# Roadmap

AssetForge is built around one priority: a genuine reference-image → 3D → engine workflow. Everything else supports that path.

## Priority 0 — release gate

- Keep the standalone CLI, installer, schemas and tests green.
- Publish a release only after its exact commit passes the local suite and hosted CI.
- Keep every optional provider optional and independently installed.

## Priority 1 — reference image to 3D to engine

1. **img2threejs image-to-spec**: run the upstream intake, texture and material analysis, then produce a reviewed ObjectSculptSpec. Status: planned; agent review gates are required.
2. **Spec-to-Three.js codegen**: implemented and verified. The TypeScript remains an editable intermediate.
3. **Render/visual review**: compile and render the generated factory and capture comparison evidence. Status: planned.
4. **GLB conversion**: convert the reviewed procedural result into a portable mesh, validate it and export. Status: planned; feature loss must be reported, not hidden.
5. **Real engine import**: test the exported package in Roblox Studio, Godot and Unreal, and record evidence. Status: Godot import and load is automated by `engine-check` (0.5.0); Unreal 5.9 headless import by `engine-check --engine unreal` (0.22.0); rendering in any engine and any Roblox Studio or Unity import are not tested.

## Priority 2 — Blender integration

**Done:** real Blender 5.2.3 detection, headless execution, `blender-skills` catalog/routing, procedural build, PBR material, mandatory `blender-asset-qa` gate, random/wire review evidence, GLB export, optimization and validation. Tested upstream revision `389f28a`; 69 upstream tests and the AssetForge end-to-end pipeline passed.

- Add controlled processing for imported `.blend` scenes (the QA-only recipe is available now).
- Expand skill routing into repeatable recipes for rigging, animation and baking after the first pipeline is stable.
- Keep Blender MCP optional and pinned (`mcp-for-blender` 2.5.0, synced with the bundle catalog); AssetForge detects uvx and the installed addon's protocol, and the verified path stays headless. The official Blender Lab MCP (1.0.3) and DCC-MCP Blender (0.2.30) are detected the same way since 0.12.4 — installed, wired into agent chats, never called by a recipe.

## Priority 3 — texture and material depth

- **comfy-kit is the recommended free local texture generator.** It owns SwarmUI/ComfyUI, models and presets; AssetForge delegates generation and imports only the result.
- **Done (0.9.0):** `texture-generate`, `texture-tileable`, `texture-pbr`, DDS output; `sprite-generate`, `image-cutout`, `pixel-art`, `sprite-slice`, `sprite-render`; `comfy-3d`.
- Add Material Maker interchange for procedural PBR graphs where a stable contract exists.
- Add texture compression and channel validation only when an official backend is verified.

## Priority 4 — simulation, editing and animation

- **Done (0.6.0):** Teardown simulator pages and films (`teardown-build`, `teardown-film`), separate from game-engine meshes.
- **Done (0.7.0):** Audio. Voice lines (Qwen3-TTS voice design and cloning, Dia nonverbals, Kokoro), sound effects (MOSS-SoundEffect v2), finishing and level checks, and Minecraft sound export.
- **Done (0.8.0):** Music. `audio-music` renders ACE-Step 1.5 through comfy-forge.
- **Done (0.8.0):** seamless bar-aligned loops for game music (`audio-music loop=true`).
- Graphite: documented manual/interchange workflow; no invented headless CLI.
- Rigging validation and UniRig after the core mesh path is stable.
- **Done (0.13.0):** text-to-motion generation. `motion-generate` through Kimodo-SOMA (`assetforge motion-setup kimodo`, provider `kimodo`) writes NPZ + SOMA-77 BVH from a prompt; the runtime installs and smoke-tests on Windows, and generation needs a text-encoder route (HF access to the gated Llama repo, or a local drop-in folder), which `doctor` reports as its own fact. Retargeting the BVH onto a character armature stays a Blender step (blender-skills `blender-animation`) until a retarget recipe is built. MotionBricks (real-time runtime) and ProtoMotions (RL training) were evaluated and rejected here; see `docs/UPSTREAM-EVALUATIONS.md`.
- Editorial video finishing (captions, platform reframe/exports, loudness targets, footage ingest) is **not** AssetForge work: it lives in the sibling Video-Forge (0.1.0, 2026-12-05). AssetForge keeps asset-video only. See `DECISIONS.md`.

## Priority 5 — distribution and agent surface

- **Done (0.22.0):** Unity and Unreal export profiles; Unreal 5.9 and Unity 6 detection; `engine-check --engine unreal`; `engines` — read-only live-MCP routes (Unreal 5.9's built-in Unreal MCP + ACP note, Unity-MCP, godot-mcp) with per-agent snippets. Remaining: web and Skyrim profiles.
- **Done (0.21.0):** AssetForge's own MCP server (`assetforge mcp` / `forge_mcp.py`, stdio, both protocol eras) over the same CLI, with `brief` cold-start discovery and detached jobs (`run --detach`, `status --wait`, `cancel`) so long runs fit inside an agent's tool call. See `docs/AGENT-SURFACE.md`.
- Optional remote GPU execution; never a core requirement.

## Explicitly not done

- img2threejs image-to-spec reconstruction and visual approval.
- Graphite automation, Roblox Studio import and a Unity batchmode import check (needs an activated Unity license).
- Rigging and batch/remote GPU support. (Image to 3D runs through comfy-forge since 0.9.0; MCP and detached jobs since 0.21.0.)

Those items stay marked as planned or unverified until executed with recorded evidence.
