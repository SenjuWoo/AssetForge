"""Build the release archive from a tag or commit, twice, and prove the bytes match.

    python scripts/build_release.py [REF] [--out DIR]

Writes into DIR (default `release/`, git-ignored):

    AssetForge-<version>.zip   git archive of the runtime payload at REF
    MANIFEST.json              every file in the zip with its size and SHA-256
    RECEIPT.json               what was built, from which commit, with which tools
    SHA256SUMS                 checksums of the three files above

The archive comes from `git archive`, so only tracked files at REF can ship, and
`.gitattributes` fixes line endings, so the machine does not change the bytes.
Maintainers and the release workflow run this same script. Exit 0 on success,
1 with one line on stderr otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The runtime payload plus every file AGENTS.md and README name (a test checks
# that). STATE.md, PLAN.md, tests, CI and lessons are source-checkout only.
PAYLOAD = [
    "VERSION", "CHANGELOG.md", "LICENSE", "README.md", "SECURITY.md", "AGENTS.md", "CLAUDE.md",
    "DECISIONS.md", "QUALITY.md", "RELEASE.md", "WORKSPACE_OWNERSHIP.md",
    "pyproject.toml", "uabs-companion.json", "upstreams.json",
    "START-HERE.bat", "Install.ps1", "Update.ps1", "assetforge.cmd", "assetforge", "forge_mcp.py",
    "bin", "src", "schemas", "docs", "examples", "integration", "node-tools", "scripts",
]


class BuildError(Exception):
    pass


def git(*args: str, binary: bool = False):
    # TZ=UTC: git archive stamps zip entries with the commit time in the local zone,
    # so the same commit would give different bytes on machines in different zones.
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, env={**os.environ, "TZ": "UTC"})
    if result.returncode != 0:
        raise BuildError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def archive(ref: str, version: str, target: Path) -> bytes:
    present = [item for item in PAYLOAD if git("ls-tree", "--name-only", ref, "--", item)]
    missing = sorted(set(PAYLOAD) - set(present))
    if missing:
        raise BuildError(f"{ref} does not contain: {', '.join(missing)}")
    # -6 is pinned: the default level is a git build option.
    git("archive", "--format=zip", "-6", f"--prefix=AssetForge-{version}/", "-o", str(target), ref, "--", *present)
    return target.read_bytes()


def manifest(zip_path: Path) -> list[dict]:
    entries = []
    with zipfile.ZipFile(zip_path) as bundle:
        for info in sorted(bundle.infolist(), key=lambda item: item.filename):
            if info.is_dir():
                continue
            entries.append({"path": info.filename, "bytes": info.file_size, "sha256": sha256(bundle.read(info))})
    return entries


def build(ref: str, out: Path) -> dict:
    commit = git("rev-parse", f"{ref}^{{commit}}")
    version = git("show", f"{commit}:VERSION").strip()
    tag = git("tag", "--points-at", commit).split()
    if f"v{version}" not in tag and ref != "HEAD":
        raise BuildError(f"{ref} is {commit[:12]} with VERSION {version}, but tag v{version} does not point at it")
    out.mkdir(parents=True, exist_ok=True)
    name = f"AssetForge-{version}.zip"
    first = archive(commit, version, out / name)
    second = archive(commit, version, out / (name + ".second"))
    (out / (name + ".second")).unlink()
    if first != second:
        raise BuildError(f"two builds of {name} differ ({sha256(first)} vs {sha256(second)})")

    files = manifest(out / name)
    forbidden = [item["path"] for item in files
                 if item["path"].split("/", 1)[1].split("/")[0] in {"tests", "lesson-inbox", ".github", ".tools", ".venv"}
                 or item["path"].split("/", 1)[1] in {"STATE.md", "PLAN.md", "INSTALLATION.json"}]
    if forbidden:
        raise BuildError(f"the archive holds files that must not ship: {', '.join(forbidden[:5])}")
    (out / "MANIFEST.json").write_text(
        json.dumps({"schema": 1, "archive": name, "version": version, "commit": commit, "files": files}, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    receipt = {
        "schema": 1,
        "archive": name,
        "version": version,
        "commit": commit,
        "commit_time": git("show", "-s", "--format=%cI", commit),
        "tags": tag,
        "source": "git archive of tracked files only",
        "payload": PAYLOAD,
        "files": len(files),
        "bytes": len(first),
        "sha256": sha256(first),
        "built_twice_identical": True,
        "tools": {"git": git("--version"), "python": platform.python_version(), "platform": sys.platform},
        "not_covered": ["optional providers (Blender, FFmpeg, Node tools, GIMP, comfy-forge, audio runtimes) are detected, not shipped"],
    }
    (out / "RECEIPT.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    lines = [f"{sha256((out / item).read_bytes())}  {item}" for item in (name, "MANIFEST.json", "RECEIPT.json")]
    (out / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the reproducible AssetForge release archive")
    parser.add_argument("ref", nargs="?", default="HEAD", help="tag or commit to build (default HEAD)")
    parser.add_argument("--out", default=str(ROOT / "release"))
    args = parser.parse_args(argv)
    try:
        receipt = build(args.ref, Path(args.out).resolve())
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
