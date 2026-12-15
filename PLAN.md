# Plan

Open work only. Shipped rows live in `CHANGELOG.md` and git history.

0.19.0 (SDF sculpt, print QA, clay sheet, flatten, GPU tenants, audio watchdog, neutral region names) shipped
2026-12-10 (tag `v0.19.0` at `31a8a0a`); its task table with evidence is in git (`git show 31a8a0a:PLAN.md`).

## Next candidates

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| P1 | Compare `print-qa` with a slicer's own report on the same meshes; add an overhang/support check | pending | - | run: print-qa vs slicer on 3 meshes | - |
| M6 | Retarget onto a Rigify and a VRM character and from an external mocap BVH; fix what the bone map gets wrong | pending | - | run: motion-retarget on each + engine-check | - |
| M7 | Optional foot-lock IK pass for motion-retarget (ground contact, no sliding) | pending | M6 | run: retarget strip shows planted feet; RETARGET-001 foot-slide metric | - |
| G1 | `comfy-3d` live end to end on an idle GPU | pending | - | run: assetforge run comfy-3d --input <picture> | - |
| G2 | Re-import + pose-a-bone export gate inside `validate` for rigged meshes | pending | - | cmd:python -m unittest discover -s tests | - |
| U1 | Unity import check (`engine-check --engine unity`) once a Unity license is activated: batchmode `-createProject` exited 198 without one; would add the glTFast package and load the GLB in a batchmode project | pending | Unity licence | run: engine-check --engine unity <file.glb> | - |
