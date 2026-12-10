# Plan

Open work only. Shipped rows live in `CHANGELOG.md` and git history.

0.18.0 owner audit shipped 2026-12-08 (tag `v0.18.0` at `8201b55`): the ranked table with evidence and the
findings with file:line are in git (`git show 8201b55:PLAN.md`).

## 0.19.0 - lessons from procedural sculpt work (2026-12-10)

Goal: fold the 16 lessons dropped 2026-12-10 (procedural figure builds and audio runs), fix the defects they
reproduce, add the sculpt/print/export routes they specify, tone down adult wording in public text, and ship.
The unpushed local 0.18.1 (version-only, no code) is folded into this release.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| L1 | `validate <file>` outside a project (or a path that is no asset id): validate the loose GLB/glTF instead of "no project"; other types name `probe` | done | - | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" | - |
| L2 | Blender preview scripts: absolute render paths, existence checked after every render, missing frames reported | done | - | cmd:python -m unittest discover -s tests -p "test_lattice.py" (Blender) | - |
| L3 | GPU tenant preflight before GPU jobs (audio, comfy, Blender renders): nvidia-smi apps/util/VRAM + foreign blender.exe, `GPU-TENANTS` WARNING in the job; MOSS low-VRAM warning and a no-progress watchdog per take | done | - | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" | - |
| L4 | Print QA step `blender.print_qa` after blender-skills QA (profile print): islands at any size, sealed voids as errors (not "flip normals"), genus, boundary edges, optional `inner_wall` wall-hole test | done | - | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" (Blender) | - |
| L5 | `sdf-sculpt` recipe: JSON bounded SDF tree (prims, smooth union/subtract/intersect, mirror, shell, offset, grooves), block evaluation, cliff scan, SDF-offset hollow shell with `inner_wall` tag, OpenVDB meshing in Blender, Taubin, largest island, .blend/.glb/.stl | done | L4 | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" (Blender) | - |
| L6 | `blender-clay-sheet` recipe: N-view clay renders + reference in one contact sheet (Cycles GPU, denoise, three area lights) | done | L2 | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" (Blender) | - |
| L7 | `blender-flatten` recipe: flat material twins from `gl_*` custom props (or viewport colour), vertex-colour route, decimate heavy meshes, GLB export | done | - | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" (Blender) | - |
| L8 | Quality bar data points (8/10 and 7.3/10 procedural figures) and the named gaps in docs, neutral wording | done | L5 | file:docs/SCULPT.md | - |
| L9 | Public text: tone down adult wording in README, docs, CHANGELOG, recipe descriptions, examples; neutral region names with old names kept as aliases | done | - | cmd:rg over public files | - |
| L10 | Owner lessons for upstream defects (blender-skills qa_check print profile; rendering relative paths) | done | L4 | file:lesson dropoffs | - |
| L11 | audio-voice: a >30 s take no longer stops the set (Whisper long-form, per-take `asr_error`); sfx prompt advice for one-off sounds | done | - | cmd:python -m unittest discover -s tests -p "test_lessons_0190.py" | - |
| R1 | 0.19.0: version, CHANGELOG, docs, QUALITY.md, verifier, push, CI on SHA, alerts, tag, release bytes + attestation, zip install + doctor | active | all | cmd:python -m unittest discover -s tests | - |

## Next candidates

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| M6 | Retarget onto a Rigify and a VRM character and from an external mocap BVH; fix what the bone map gets wrong | pending | - | run: motion-retarget on each + engine-check | - |
| M7 | Optional foot-lock IK pass for motion-retarget (ground contact, no sliding) | pending | M6 | run: retarget strip shows planted feet; RETARGET-001 foot-slide metric | - |
| G1 | `comfy-3d` live end to end on an idle GPU | pending | - | run: assetforge run comfy-3d --input <picture> | - |
| G2 | Re-import + pose-a-bone export gate inside `validate` for rigged meshes | pending | - | cmd:python -m unittest discover -s tests | - |
