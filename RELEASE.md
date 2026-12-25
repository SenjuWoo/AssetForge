# Release process

The one release path. The version lives in `VERSION`; `pyproject.toml`, `src/assetforge/__init__.py`,
`WORKSPACE_OWNERSHIP.md` and the top `CHANGELOG.md` entry mirror it and a test checks them. A patch
version is a fix; a minor version changes behaviour or the CLI contract. A mistake after a tag is
published gets a new patch version: never move a published tag or replace a published asset.

1. **Gate, locally, with the real providers installed** (Blender tests must run, not skip), on the
   final tree:

   ```text
   python scripts/gate.py
   assetforge verify --json
   powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1 -DryRun
   python scripts/build_release.py HEAD --out release
   ```

   `gate.py` is the whole suite, one process per test class, several at once; `python -m unittest
   discover -s tests` gives the same result one test at a time.

   Record the result in `QUALITY.md` (header: version and the assessed commit) and `STATE.md`
   (last known-good).

2. **Push `main`** and wait for every check on that exact commit: the test matrix, the wheel and
   archive build, the installer job (Windows PowerShell 5.1: dry run, install, `.venv` built from
   the base Python, rollback, uninstall) and CodeQL. Then confirm there are no open Dependabot,
   code-scanning or secret-scanning alerts.

3. **Tag and push the tag** from the green commit:

   ```text
   git tag v<version> <sha>
   git push origin v<version>
   ```

   The `release` workflow checks the tag against `VERSION` and the changelog, confirms CI is green
   on the commit and no code-scanning alert is open, builds `AssetForge-<version>.zip` twice from the tag, attests it and publishes it
   with `SHA256SUMS`, `MANIFEST.json` and `RECEIPT.json`. The release body is the changelog entry.

4. **Verify what was published**: download the zip, compare its SHA-256 with `SHA256SUMS` and with
   a local `python scripts/build_release.py v<version>`, run
   `gh attestation verify AssetForge-<version>.zip -R SenjuWoo/AssetForge`, extract it, run
   `Install.ps1`, then `assetforge.cmd --version` and `assetforge.cmd doctor`.

5. **Install on this PC** (the release ends here): in the checkout, run the documented installer
   exactly as a user would, from Windows PowerShell 5.1 with `PSModulePath` cleared for the child:

   ```text
   powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1
   assetforge --version
   assetforge doctor
   ```

   It rebuilds `.venv` from the base Python (keeping the path, which Video-Forge reads), keeps the
   previous one as `.venv.prev`, and records the version and interpreter in `INSTALLATION.json`.
   The `assetforge` on the PATH runs this checkout, so `--version` must print the new version and
   `doctor` must show the `install` check PASS. AssetForge installs no skill copies.

The archive holds the runtime payload plus every file `AGENTS.md` and `README.md` name (the list is
`PAYLOAD` in `scripts/build_release.py`; a test checks it). `STATE.md`, `PLAN.md`, tests and CI
files do not ship.
