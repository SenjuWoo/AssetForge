"""Run the whole test suite in parallel, one process per test class.

    python scripts/gate.py                 every test, several at once
    python scripts/gate.py lattice audio   only classes whose module or name contains a word
    python scripts/gate.py --jobs 2        fewer at once (a busy PC)
    python scripts/gate.py --patience 10   time limits ten times as long: tells slow from broken on a PC at full load
    python scripts/gate.py --json          one JSON document on stdout

The same tests as `python -m unittest discover -s tests`, with the same result.
Classes that start a heavy program (Blender, Unreal, GIMP, an audio runtime) share a
smaller lane, so a parallel run does not put the machine out of memory. Durations are
remembered in the temp folder and the slowest classes start first.

Exit 0 when every class passed, 1 when one failed, 2 when nothing matched.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
TIMES = Path(tempfile.gettempdir()) / "assetforge-gate-times.json"
HEAVY_SECONDS = 6.0  # a class that took longer than this last time starts real programs
COUNT = re.compile(r"^Ran (\d+) tests? in", re.M)
SKIPS = re.compile(r"skipped=(\d+)")
# Stretches the limits a test gives the programs it starts. Short ones stay: a test that waits for a timeout means it.
PATIENT = """import subprocess, sys, unittest
times = float(sys.argv.pop(1))
def longer(timeout):
    return timeout * times if timeout and timeout >= 30 else timeout
communicate, wait = subprocess.Popen.communicate, subprocess.Popen.wait
subprocess.Popen.communicate = lambda self, input=None, timeout=None: communicate(self, input, longer(timeout))
subprocess.Popen.wait = lambda self, timeout=None: wait(self, longer(timeout))
unittest.main(module=None)
"""


def classes(words: list[str]) -> list[str]:
    """Every `module.Class` with tests in it, read by unittest itself."""
    sys.path[:0] = [str(ROOT / "src"), str(TESTS)]
    found: list[str] = []

    def walk(suite) -> None:
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                walk(item)
                continue
            if type(item).__name__ == "_FailedTest":  # the module does not import: run it to show why
                name = item.id().rsplit(".", 1)[-1]
            else:
                name = f"{type(item).__module__}.{type(item).__name__}"
            if name not in found:
                found.append(name)

    walk(unittest.defaultTestLoader.discover(str(TESTS), top_level_dir=str(TESTS)))
    return [name for name in found if not words or any(word.lower() in name.lower() for word in words)]


def run_class(name: str, patience: float = 1.0) -> dict:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "src"), str(TESTS), os.environ.get("PYTHONPATH", "")]),
               PYTHONIOENCODING="utf-8")
    # A test never queues behind a real job of the person at this PC, and never makes one queue. --heavy bounds the load.
    env["ASSETFORGE_GPU_LOCK"] = str(Path(tempfile.gettempdir()) / "assetforge-gate" / f"{name}.lock")
    env.setdefault("ASSETFORGE_SIDES", "0")  # its own tests use a stand-in; no other test measures a mesh with the real eyeproof
    start = ["-m", "unittest"]
    if patience > 1:
        start = ["-c", PATIENT, str(patience)]
        env.setdefault("GIMP_MCP_TIMEOUT", str(300 * patience))
    started = time.time()
    proc = subprocess.run([sys.executable, "-W", "error::DeprecationWarning", *start, "-v", name], cwd=ROOT, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    text = proc.stdout + proc.stderr
    ran, skipped = COUNT.search(text), SKIPS.search(text)
    return {"name": name, "ok": proc.returncode == 0 or (proc.returncode == 5 and "skipped" in text),
            "seconds": round(time.time() - started, 1), "tests": int(ran.group(1)) if ran else 0,
            "skipped": int(skipped.group(1)) if skipped else 0,
            "skips": sorted(set(re.findall(r"\.\.\. skipped ['\"](.+?)['\"]$", text, re.M))), "output": text}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("words", nargs="*", help="only classes whose module or class name contains one of these")
    parser.add_argument("--jobs", type=int, default=max(2, min(8, (os.cpu_count() or 4) // 2)), help="processes at once")
    parser.add_argument("--heavy", type=int, default=3, help="how many of them may be heavy programs")
    parser.add_argument("--patience", type=float, default=1.0, help="multiply the time limits of the programs tests start")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    names = classes(args.words)
    if not names:
        print("no test class matches", file=sys.stderr)
        return 2
    try:
        times = json.loads(TIMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        times = {}
    names.sort(key=lambda name: -times.get(name, HEAVY_SECONDS))
    lane = threading.Semaphore(max(1, args.heavy))
    started = time.time()

    def work(name: str) -> dict:
        if times.get(name, 0.0) > HEAVY_SECONDS:
            with lane:
                result = run_class(name, args.patience)
        else:
            result = run_class(name, args.patience)
        if not args.json:
            print(f"{'ok  ' if result['ok'] else 'FAIL'} {result['seconds']:6.1f}s {result['tests']:3d} {name}", flush=True)
        return result

    # The heavy lane blocks a worker while it waits, so it gets workers of its own.
    with ThreadPoolExecutor(max_workers=max(1, args.jobs) + max(1, args.heavy)) as pool:
        results = list(pool.map(work, names))
    failed = [item for item in results if not item["ok"]]
    times.update({item["name"]: item["seconds"] for item in results})
    try:
        TIMES.write_text(json.dumps(times), encoding="utf-8")
    except OSError:
        pass
    summary = {"ok": not failed, "classes": len(results), "tests": sum(item["tests"] for item in results),
               "skipped": sum(item["skipped"] for item in results), "seconds": round(time.time() - started, 1),
               "failed": [item["name"] for item in failed],
               "skip_reasons": sorted({reason for item in results for reason in item["skips"]})}
    if args.json:
        print(json.dumps({**summary, "output": {item["name"]: item["output"][-6000:] for item in failed}}, indent=2))
    else:
        for item in failed:
            print(f"\n===== {item['name']}\n{item['output'][-6000:]}")
        print(f"\n{'OK' if not failed else 'FAILED'}: {summary['tests']} tests in {summary['classes']} classes, "
              f"{summary['skipped']} skipped, {len(failed)} failed class(es), {summary['seconds']} s")
        for reason in summary["skip_reasons"]:
            print(f"  skipped: {reason}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
