# Plan

Open work only. Shipped rows live in `CHANGELOG.md` and git history.

## 0.18.0 - owner audit (2026-12-08)

Goal: audit every module against current primary sources, fix what is broken or fragile, fill the open
gaps (masked-edit lesson, Kimodo env lesson, PLAN M5 motion-retarget), and ship through the release path.
Baseline @ `9650b12`: 591 tests OK / 2 skipped in 468 s; `verify` 1.6 s, failures []; `--version` 0.15 s,
`doctor` 0.44 s, `verify --quick` 0.62 s; import `assetforge.cli` 16.5 ms.
After @ `3bf9ac8`: 648 tests OK / 2 skipped in 671 s (57 new tests, incl. Blender retarget runs of 74-112 s). Same-hour wall times (noisy machine; three runs each): `--version` 0.18-0.29 s, `doctor` 3.2 s cold then 0.54-0.57 s warm (F4 walks every root to depth 3: 877 dirs instead of a capped 400), `verify --quick` 0.94-0.98 s (0.56 s inside; the image-lattice smoke's numpy import moved to the full run), `verify` 2.0-2.5 s (three new smokes), `capabilities` 0.68 s.

Ranked: broken first (wrong result a user gets), then fragile, then features, then hygiene.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| A1 | Child interpreters inherit PYTHONPATH/PYTHONHOME/VIRTUAL_ENV: `util.child_env` (None removes a variable, `isolate_python`), Kimodo runs `-I` + isolated + cwd=out, GIMP/ComfyUI/SwarmUI children isolated | done | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); run:motion-generate under a PYTHONPATH that shadows Pillow @ 5b18785 tree exit=0 (382 s, stderr empty) |
| A2 | Kimodo child cannot see the token/weights detection counted: pass HF_TOKEN_PATH and HF_HUB_CACHE, drop an incomplete TEXT_ENCODERS_DIR | done | A1 | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A3 | image-lattice inverse diverges above amount ~50 (fixed-point step): Newton step to tolerance, residual in report, clamped-end `t` fix | done | - | cmd:python -m unittest discover -s tests -p "test_lattice.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); test_audit_0180 inverse residual <= INVERSE_TOLERANCE (0.05 px) at amounts 50, 120, 150 |
| A4 | Jiggle chest drivers lose a side (`Breast_L/R`, Daz `lPectoral/rPectoral` share bucket C), VRM `J_Sec_*_Bust*` unmatched | done | - | cmd:python -m unittest discover -s tests -p "test_jiggle.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A5 | LATTICE-2D evidence: extent ignores alpha (cut-out sprites read wrong), passes on any change in either direction | done | A3 | cmd:python -m unittest discover -s tests -p "test_lattice.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A6 | image-edit mask controls: `mask_falloff`, `mask_feather`, `mask_center` (no band collapse), `protect` input, paste-back, measured inside/outside/protected diffs (EDIT-OUTSIDE, EDIT-PROTECT); docs claim fixed; closes lesson 20261207-002009 | done | - | cmd:python -m unittest discover -s tests -p "test_comfy_forge.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A7 | Install.ps1 `-WithImages` installs no numpy and lets the venv borrow system Pillow; `-Uninstall` deletes MCP venvs other installers put in `.tools` | done | - | cmd:CI installer job (images owned by .venv, .tools gone) | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); run:scratch-zip Install.ps1 -WithImages -WithNodeTools @ 97ae6be exit=0 (Pillow 13.0.0, numpy 2.5.5 in .venv; -Uninstall left no .venv/.tools) |
| A8 | `audio-setup`/`motion-setup --json` print progress to stderr on success (contract: stderr empty) | done | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A9 | Video: boomerang plays frame 0 twice; timecode decode wrong past ~3,440 frames; fps `0/0` exits 6; crf 0 or >51 accepted then fails | done | - | cmd:python -m unittest discover -s tests -p "test_video.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); test_video real FFmpeg boomerang + 4/5-block reader @ a3520c3 |
| A10 | `convert_image`: CMYK to PNG fails; palette pictures resized with NEAREST | done | - | cmd:python -m unittest discover -s tests -p "test_images.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A11 | Audio batch line names differing only by case overwrite each other on NTFS | done | - | cmd:python -m unittest discover -s tests -p "test_audio.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| A12 | `capabilities` lists 0.9-era recipes (no image-edit/lattice/jiggle/motion/gimp, gimp-mcp still PLANNED); README says 31 recipes | done | N1 | cmd:assetforge capabilities --json | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); cmd:assetforge verify --json @ 3bf9ac8 exit=0 (failures []) |
| F1 | GIMP/ComfyUI/SwarmUI join the kill-on-close job after they start (`popen_in_job` exists for this race) | done | A1 | cmd:python -m unittest discover -s tests -p "test_2d_recipes.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F2 | cmd.exe shim passes `=` and `,` bare: `--port=8080` reaches a .bat as two arguments | done | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F3 | Failed `motion-setup` re-run leaves the old ready marker | done | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F4 | Owner search: 400-dir cap shared by all roots (later roots never searched), nested roots walked twice, one walk per provider | done | - | cmd:python -m unittest discover -s tests -p "test_providers.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F5 | A set but dead COMFYUI_URL silently falls back to local ports | done | - | cmd:python -m unittest discover -s tests -p "test_audit_regressions.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F6 | A slow GIMP reply is reported as "not reachable, open GIMP" | done | - | cmd:python -m unittest discover -s tests -p "test_gimp.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F7 | Every image job starts PowerShell for the comfy interpreter, twice on fallback (~0.4 s each) | done | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F8 | `blenderskills.revision` follows GIT_DIR from a hook | done | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F9 | GLB repair replaces without the Windows retry; GLB-011 extension list predates 2026 ratifications | done | - | cmd:python -m unittest discover -s tests -p "test_glb.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F10 | Blender scripts: preview EEVEE id hard-coded (fails on 4.2-4.5), Grease-Pencil-only .blend has no bounds, previews leave the user's World changed, jiggle rescales non-deform vertex groups | done | - | cmd:python -m unittest discover -s tests -p "test_lattice.py" (Blender) | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); test_lattice/test_jiggle Blender 5.3.1 @ 072a918 tree (UserWorld untouched, stroke-only cage) |
| F11 | audioedit/video `_run` bypass `util.run` (no job object, no kill-tree); three `ffprobe_for` contracts | done | A1 | cmd:python -m unittest discover -s tests | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| F12 | TEX-NORMAL blue check cannot fail; AUDIO-005 silent without ffprobe | done | - | cmd:python -m unittest discover -s tests -p "test_texture.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| N1 | `motion-retarget` recipe (old M5): BVH onto a GLB/.blend armature via Blender + blender-skills `retarget.run`, baked action, GLB export, GLB-013, preview, RETARGET-VISUAL gate | done | - | cmd:assetforge run motion-retarget (real BVH onto a rig) | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); run:motion-retarget Kimodo walk onto A-pose rig @ 072a918 tree exit=0 (RETARGET-001 PASS 22/22 bones, travel 5.83 m, drift 0.004 mm); cmd:assetforge engine-check @ same exit=0 (Godot 4.7.2, clip Walk) |
| N2 | `probe` routes: image-edit, image-finish, video files, skinned GLB -> jiggle/lattice/retarget, BVH -> retarget | done | N1 | cmd:python -m unittest discover -s tests -p "test_rig_materials_probe.py" | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped) |
| N3 | `verify` smokes for image-cutout, image-finish, image-lattice | done | - | cmd:assetforge verify --json | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); cmd:assetforge verify --json @ 3bf9ac8 exit=0 (failures []) |
| H1 | Tests leak TemporaryDirectory objects (ResourceWarning noise in every run) | done | - | cmd:python -W error::ResourceWarning -m unittest discover -s tests | cmd:python -m unittest discover -s tests @ 3bf9ac8 exit=0 (648 OK, 2 skipped); full suite with -W always::ResourceWarning @ 3bf9ac8: 0 warnings (was 7 TemporaryDirectory leaks + 3 sockets) |
| H2 | STATE.md/PLAN.md current truth only; lessons folded and closed; owner lessons for findings | done | all | file:STATE.md | file:STATE.md rewritten to current truth (148 -> 60 lines); lessons 20261207-002009 and 20261207-234848 folded and closed; blender-skills lesson filed (SOMA auto map) |
| R1 | 0.18.0: version mirrors, CHANGELOG, docs, QUALITY.md, verifier, push, CI on SHA, alerts, tag, release asset bytes + attestation, zip install + doctor | active | all | cmd:python -m unittest discover -s tests | - |

### Decisions

Findings with locations (pre-fix line numbers @ `9650b12`):

- A1 `util.py:246` merged `os.environ` with no way to remove a key; `motion.py:247,287,370` ran the
  Kimodo interpreter without `-I`; `gimp.py:185` (GIMP 3 bundled Python has no `._pth`), `comfybackend.py:194,277`.
  Repro: foreign PYTHONPATH -> `ImportError` in the child. Blender ignores PYTHONPATH by default; AssetForge's
  own `sys.executable` children keep the environment on purpose.
- A2 `motion.py:100-143` detection reads `~/.cache/huggingface/{token,hub}`, `motion.py:356` forces
  `HF_HOME=<motion home>/hf` on the child (huggingface_hub then reads only `HF_HOME/token`, `HF_HOME/hub`).
- A3 `lattice.py:278-284,397-400`: residual 1.3 px @ amount 50, 49 px @ 90, 559 px @ 150 (numpy path).
- A4 `data/blender/jiggle.py:150-164,433`; `lattice.py:592` patterns lack `bust`.
- A5 `lattice.py:453-466` keys on corner RGB; `runner.py:2289` passes on any width change.
- A6 `runner.py:909` passed neither falloff nor centre; `lattice.py:511` set every band's cy to the centre.
  Lesson measured feature drift at the feather (belly_button 13.9). Paste-back makes untouched pixels
  byte-exact; protect is multiplied in so keep wins.
- A7 `Install.ps1:117` Pillow only; venv is `--system-site-packages`, so pip was satisfied by system copies.
- A9 `video.py:129` (19 frames for 10, seamless is 18), `video.py:181-182,285-291` (1/(16*215) resolution),
  `video.py:78`, `cli.py:518`.
- F4 measured on this PC: old walk 400 dirs, 0.08 s warm, never reached the last roots; new walk 877 dirs
  (complete to depth 3), 0.32-0.35 s warm, four lookups in one sweep share it (0.52 s for four misses).
- F5 changes an earlier decision (dead COMFYUI_URL fell back): a set variable is a decision, as for every
  executable variable.
- Kept: Blender children inherit the environment (Blender needs `--python-use-system-env` to read it).
