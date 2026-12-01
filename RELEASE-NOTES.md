# AssetForge 0.9.4 — img2threejs 2.x blocked specs and stale skill pointers

A maintenance release for the img2threejs integration, tested against img2threejs 2.0.1, its latest release.

## Changed

- `img2threejs-codegen`: img2threejs 2.x refuses an ObjectSculptSpec that fails its strict-quality gate. The job now names how many problems there are, the first three, and upstream's next action, and keeps the full BLOCKED report in the asset's `work` folder. Before, it failed with the cut-off tail of a JSON dump.
- `img2threejs-codegen` takes `pass`, a build pass id such as `blockout-pass`; left empty, the spec's current unlocked pass is generated. Flags an older generator does not declare are not passed to it.
- Detection picks the newest valid img2threejs across the agent-host skill folders and the per-commit releases `npx img2threejs install` keeps, instead of the first folder in a fixed order.
- `doctor` warns (`img2threejs-notice`) about a pointer skill — a `SKILL.md` without the tool — that is older than the installed img2threejs, and names its folder: an agent host that loads it reads outdated instructions.

## Verified

Windows 11, Python 3.14, img2threejs 2.0.1: a valid upstream fixture spec generates its factory; a fixture that fails the quality gate fails the job with 17 problems summarised and the report kept; `img2threejs-probe` succeeds on a PNG. The full local suite passes.

## Not verified

No other recipe changed. A full image-to-model reconstruction remains an agent-driven img2threejs workflow and is not automated by AssetForge.
