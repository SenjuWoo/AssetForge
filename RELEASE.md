# Release checklist — AssetForge 0.9.7

Public stable release. Earlier tags remain unchanged.

## Repository metadata

**Description**

> Standalone, agent-friendly toolkit for AI-assisted 2D/3D asset production, validation and game-engine export.

**Release title**

`AssetForge 0.9.7 — GIMP recipes run headless; gimp-mcp 0.8.0 verified`

## Pre-publication checklist

- [ ] Working tree is clean; `VERSION`, `pyproject.toml`, `__init__.py` and `CHANGELOG.md` agree on `0.9.7`.
- [ ] Full local suite passes with real Blender installed (the conversion and game-ready tests run, not skip).
- [ ] Showcase GLB inspection/validation passes and the generator reproduces the committed GLB SHA-256.
- [ ] Fresh wheel and source distributions build successfully.
- [ ] README and `docs/PROVIDERS.md` accurately separate discovered skills from exercised skills.
- [ ] No machine paths, credentials, local `.tools` or generated private outputs are tracked.
- [ ] Hosted CI is green on the exact commit.
- [ ] Dependabot, code-scanning and secret-scanning alerts are clear.

## Publication steps

The release is published from the green `main` commit as `v0.9.7`. Build `AssetForge-0.9.7.zip` from the tagged source snapshot with:

```bash
git archive --format=zip --prefix=AssetForge-0.9.7/ -o AssetForge-0.9.7.zip v0.9.7 \
  VERSION CHANGELOG.md LICENSE README.md ROADMAP.md RELEASE-NOTES.md pyproject.toml \
  AGENTS.md START-HERE.bat Install.ps1 Update.ps1 assetforge.cmd assetforge src schemas docs examples integration

gh release create v0.9.7 --repo SenjuWoo/AssetForge \
  --title "AssetForge 0.9.7 — GIMP recipes run headless; gimp-mcp 0.8.0 verified" \
  --notes-file RELEASE-NOTES.md AssetForge-0.9.7.zip
```

Verify the tag resolves to the release commit, download the asset, compare its SHA-256, extract it and run `Install.ps1`, then confirm `assetforge.cmd --version` reports `0.9.7`.
