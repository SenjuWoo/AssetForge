# Release process

The version lives in `VERSION`; `pyproject.toml`, `src/assetforge/__init__.py`,
`WORKSPACE_OWNERSHIP.md` and the top `CHANGELOG.md` entry mirror it and a test checks them.

1. **Gate, locally, with the real providers installed** (Blender tests must run, not skip):

   ```text
   python -m unittest discover -s tests
   assetforge verify --json
   python scripts/build_release.py HEAD --out release
   ```

2. **Push `main`** and wait for every check on that exact commit: the test matrix, the wheel and
   archive build, the installer job and CodeQL. Then confirm there are no open Dependabot,
   code-scanning or secret-scanning alerts.

3. **Tag and push the tag** from the green commit:

   ```text
   git tag v<version> <sha>
   git push origin v<version>
   ```

   The `release` workflow checks the tag against `VERSION` and the changelog, confirms CI is green
   on the commit, builds `AssetForge-<version>.zip` twice from the tag, attests it and publishes it
   with `SHA256SUMS`, `MANIFEST.json` and `RECEIPT.json`. The release body is the changelog entry.

4. **Verify what was published**: download the zip, compare its SHA-256 with `SHA256SUMS` and with
   a local `python scripts/build_release.py v<version>`, run
   `gh attestation verify AssetForge-<version>.zip -R SenjuWoo/AssetForge`, extract it, run
   `Install.ps1`, then `assetforge.cmd --version` and `assetforge.cmd doctor`.

The archive holds the runtime payload only (the list is `PAYLOAD` in `scripts/build_release.py`).
State, plans, validation notes, tests and CI files do not ship.
