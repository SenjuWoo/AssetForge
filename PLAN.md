# Plan

Open work only. Shipped rows live in `CHANGELOG.md` and git history.

0.18.0 owner audit shipped 2026-12-08 (tag `v0.18.0` at `8201b55`): the ranked table with evidence and the
findings with file:line are in git (`git show 8201b55:PLAN.md`).

## Next candidates

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| M6 | Retarget onto a Rigify and a VRM character and from an external mocap BVH; fix what the bone map gets wrong | pending | - | run: motion-retarget on each + engine-check | - |
| M7 | Optional foot-lock IK pass for motion-retarget (ground contact, no sliding) | pending | M6 | run: retarget strip shows planted feet; RETARGET-001 foot-slide metric | - |
| G1 | `comfy-3d` live end to end on an idle GPU | pending | - | run: assetforge run comfy-3d --input <picture> | - |
| G2 | Re-import + pose-a-bone export gate inside `validate` for rigged meshes | pending | - | cmd:python -m unittest discover -s tests | - |
