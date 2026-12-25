"""Who else is on the GPU before a GPU job starts.

AssetForge's GPU lock (audio.gpu_lock) only queues AssetForge's own jobs. A
SwarmUI or ComfyUI started by someone else, a local LLM server, another
session's Blender render or a game can hold most of the card, and a job then
crawls (Cycles views went from 5 s to 220 s) or stalls without a take. This
module reads `nvidia-smi` once and names those tenants so the job record
explains a slow run instead of leaving it a mystery.

On Windows (WDDM) nvidia-smi lists every process with a GPU context and gives
no per-process memory, so tenants are picked by name and the card's own
utilisation and memory use carry the numbers.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

# Process names (or path fragments) that load real GPU work. Everything else
# nvidia-smi lists on Windows is a desktop app with a display context.
HEAVY = (
    "blender", "python", "pythonw", "llama-server", "llama", "ollama", "koboldcpp", "lm studio", "lms.exe",
    "swarmui", "comfyui", "invokeai", "vllm", "text-generation", "resolve", "topaz", "\\steamapps\\common\\",
)
BUSY_UTIL = 30          # percent: above this the card is already working for someone
LOW_FREE_SHARE = 0.25   # free memory below this share of the card counts as crowded


def _smi() -> str | None:
    return os.environ.get("NVIDIA_SMI_EXE") or shutil.which("nvidia-smi")


def _query(exe: str, args: list[str], timeout: float) -> str | None:
    try:
        done = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout,
                              errors="replace", stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def parse_gpu(text: str) -> dict | None:
    """First GPU of `--query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits`."""
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) >= 3:
            try:
                util, used, total = (int(float(part)) for part in parts[:3])
            except ValueError:
                continue
            return {"util": util, "used_mib": used, "total_mib": total, "free_mib": max(total - used, 0)}
    return None


def parse_apps(text: str, own: set[int] | None = None, heavy: bool = True) -> list[dict]:
    """Heavy tenants from `--query-compute-apps=pid,process_name,used_memory --format=csv,noheader,nounits`;
    with heavy=False the rest of the list, mostly desktop programs."""
    own = own or set()
    tenants = []
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        pid, path = int(parts[0]), parts[1]
        if pid in own:
            continue
        lowered = path.lower()
        name = re.split(r"[\\/]", path)[-1] or path
        if any(mark in lowered for mark in HEAVY) == heavy:
            memory = parts[2] if len(parts) > 2 else ""
            entry = {"pid": pid, "name": name}
            if memory.isdigit():
                entry["used_mib"] = int(memory)
            tenants.append(entry)
    return tenants


def snapshot(timeout: float = 5.0) -> dict | None:
    """The card's load and its heavy tenants, or None when nvidia-smi is absent or does not answer."""
    exe = _smi()
    if not exe:
        return None
    gpu = parse_gpu(_query(exe, ["--query-gpu=utilization.gpu,memory.used,memory.total",
                                 "--format=csv,noheader,nounits"], timeout) or "")
    if gpu is None:
        return None
    apps = _query(exe, ["--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"], timeout)
    gpu["tenants"] = parse_apps(apps or "", {os.getpid(), os.getppid()})
    gpu["others"] = sorted({entry["name"] for entry in parse_apps(apps or "", {os.getpid(), os.getppid()}, heavy=False)})
    labels = _command_lines([tenant["pid"] for tenant in gpu["tenants"]], timeout)
    for tenant in gpu["tenants"]:
        what = label(labels.get(tenant["pid"], ""))
        if what:
            tenant["what"] = what
    return gpu


def label(command_line: str) -> str:
    """The script or module a process runs, short: `ComfyUI/main.py`, `-m llama_cpp.server`."""
    tokens = re.findall(r'"[^"]*"|\S+', command_line or "")
    tokens = [token.strip('"') for token in tokens]
    for index, token in enumerate(tokens[1:], 1):
        if token == "-m" and index + 1 < len(tokens):
            # a module name (python -m x.y) or a model file (llama-server -m D:\models\x.gguf)
            return "-m " + re.split(r"[\\/]", tokens[index + 1])[-1]
        if token.lower().endswith((".py", ".pyw", ".blend", ".dll")):
            parts = re.split(r"[\\/]", token)
            return "\\".join(parts[-2:])
    return ""


def _command_lines(pids: list[int], timeout: float) -> dict[int, str]:
    """pid -> command line for a few processes (Windows: one CIM query; elsewhere /proc)."""
    if not pids:
        return {}
    if os.name != "nt":
        found = {}
        for pid in pids:
            try:
                found[pid] = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
        return found
    query = " or ".join(f"ProcessId={int(pid)}" for pid in pids[:16])
    script = (f"Get-CimInstance Win32_Process -Filter '{query}' | "
              "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    out = _query("powershell", ["-NoProfile", "-NonInteractive", "-Command", script], timeout) or ""
    found = {}
    for line in out.splitlines():
        pid, _, command = line.partition("\t")
        if pid.strip().isdigit():
            found[int(pid)] = command.strip()
    return found


def tenant_names(snap: dict) -> list[str]:
    return sorted({tenant["name"] + (f" ({tenant['what']})" if tenant.get("what") else "") for tenant in snap.get("tenants", [])})


def holders(snap: dict | None) -> str:
    """Who is on the card, for a message about memory that is gone. nvidia-smi gives no amount per program on Windows,
    so this names candidates and does not say which one holds how much."""
    if snap is None:
        return "the programs on the GPU are unknown (nvidia-smi does not answer)"
    names, others = tenant_names(snap), snap.get("others") or []
    if names:
        return "on the GPU now: " + ", ".join(names[:8]) + ("" if len(names) <= 8 else f" and {len(names) - 8} more")
    if others:
        return ("no program known for heavy GPU work is listed; one of these may hold it: " + ", ".join(others[:12])
                + ("" if len(others) <= 12 else f" and {len(others) - 12} more"))
    return "nvidia-smi lists no other program"


def verdict(snap: dict | None) -> tuple[str, str]:
    """(status, detail) for the GPU-TENANTS check: WARNING when the card is busy, crowded or shared."""
    if snap is None:
        return "NOT_TESTED", "nvidia-smi not found or not answering; GPU load unknown"
    names = tenant_names(snap)
    load = (f"GPU {snap['util']}% busy, {snap['used_mib']}/{snap['total_mib']} MiB in use "
            f"({snap['free_mib']} MiB free)")
    reasons = []
    if snap["util"] > BUSY_UTIL:
        reasons.append("already working for another process")
    if snap["total_mib"] and snap["free_mib"] < snap["total_mib"] * LOW_FREE_SHARE:
        reasons.append("little memory left")
    if names:
        reasons.append("shared with " + ", ".join(names[:8]) + ("" if len(names) <= 8 else f" and {len(names) - 8} more"))
    if reasons:
        return "WARNING", (f"{load}; {'; '.join(reasons)}. The AssetForge GPU lock does not cover these programs: "
                           "expect a slower run (renders several times slower, model loads can stall) or close them first")
    return "PASS", f"{load}; no other heavy GPU program found"


# The snapshot taken when this process last entered the GPU lock, for the
# runner to put in the job's checks. Cached briefly: a recipe that takes the
# lock several times (generate, then score) reads the card once.
_NOTED: dict | None = None
_CACHE: tuple[float, dict | None] | None = None
CACHE_SECONDS = 60.0


def enabled() -> bool:
    return os.environ.get("ASSETFORGE_GPU_PREFLIGHT", "").strip().lower() not in ("0", "off", "false", "no")


# How long a job waits for memory that another program holds, in seconds. As long as the audio worker's own stall limit
# for a take: a job that finds the card full fails no later than it did by stalling, and before it loads a model.
MEMORY_WAIT = 300.0
MIN_FREE_MIB = 6000     # with less than this free after the wait the job stops; from here up it starts, with a warning
MEMORY_POLL = 5.0


class GpuFull(RuntimeError):
    pass


def _seconds_or_mib(name: str, default: float) -> float:
    """The variable's number; what is none (words, nan, inf, a minus) is the default, never "off" or "for ever"."""
    try:
        value = float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default
    return value if 0 <= value < float("inf") else default


def wait_for_memory(need_mib: int, what: str, told=None, limit: float | None = None, probe=None, clock=time.monotonic, sleep=time.sleep) -> float:
    """Wait until `need_mib` of GPU memory are free, for at most `limit` seconds (ASSETFORGE_GPU_MEMORY_WAIT); returns
    the seconds waited. Raises GpuFull, naming the programs on the card, when less than ASSETFORGE_AUDIO_MIN_FREE_MIB
    are free by then. It only looks: no other program is touched. Unknown memory (no nvidia-smi, no answer), a card
    smaller than `need_mib` and a minimum of 0 change nothing: the job goes on as if nobody had asked."""
    global _CACHE
    floor = min(_seconds_or_mib("ASSETFORGE_AUDIO_MIN_FREE_MIB", MIN_FREE_MIB), need_mib)
    limit = _seconds_or_mib("ASSETFORGE_GPU_MEMORY_WAIT", MEMORY_WAIT) if limit is None else limit
    if not enabled() or floor <= 0:
        return 0.0
    started = clock()
    said = False
    while True:
        snap = (probe or snapshot)()
        waited = clock() - started
        if snap is not None:
            _CACHE = (time.monotonic(), snap)       # what note() reports is the card as the job finds it
        if snap is None or snap["total_mib"] < need_mib or snap["free_mib"] >= need_mib:
            return waited if said else 0.0
        if waited >= limit:
            if snap["free_mib"] >= floor:
                return waited if said else 0.0
            raise GpuFull(f"{what} needs about {need_mib} MiB of GPU memory and only {snap['free_mib']} of {snap['total_mib']} MiB are free"
                          f" (waited {waited:.0f} s); {holders(snap)}. AssetForge closes no other program: close one, or let the job wait longer "
                          "(ASSETFORGE_GPU_MEMORY_WAIT, in seconds); ASSETFORGE_AUDIO_MIN_FREE_MIB=0 runs anyway")
        if not said and told is not None:
            told(f"waiting for GPU memory, for at most {limit:g} s: {snap['free_mib']} of {snap['total_mib']} MiB are free and {what} "
                 f"needs about {need_mib}; {holders(snap)}")
        said = True
        sleep(min(MEMORY_POLL, max(0.05, limit - waited)))


def note(waited: float = 0.0, memory: float = 0.0) -> dict | None:
    """Read the card now (or reuse a reading under a minute old) and keep it for `take()`.
    `waited` is how long the job queued behind another AssetForge GPU job, `memory` how long it waited for memory."""
    global _NOTED, _CACHE
    if not enabled():
        if waited < 1:
            return None
        _NOTED = {"snapshot": None, "status": "PASS", "detail": f"waited {waited:.0f} s for another AssetForge GPU job"}
        return _NOTED
    now = time.monotonic()
    if _CACHE is None or now - _CACHE[0] > CACHE_SECONDS:
        _CACHE = (now, snapshot())
    snap = _CACHE[1]
    status, detail = verdict(snap)
    if waited >= 1:
        detail = f"waited {waited:.0f} s for another AssetForge GPU job; " + detail
    if memory >= 1:
        detail = f"waited {memory:.0f} s for GPU memory; " + detail
    # Reported in the job's checks, not on stderr: a successful --json command keeps stderr empty.
    _NOTED = {"snapshot": snap, "status": status, "detail": detail}
    return _NOTED


def take() -> dict | None:
    """The reading noted since the last call, once."""
    global _NOTED
    noted, _NOTED = _NOTED, None
    return noted
