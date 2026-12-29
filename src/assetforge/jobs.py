"""Background jobs: run a recipe in its own process and poll it from anywhere.

`assetforge run RECIPE --detach` writes a QUEUED job record, starts a worker
process (`assetforge run ... --job ID`, stdout to the job folder's
`result.json`, stderr to `worker.log`) and returns at once. The worker runs
the recipe against that record: `status` moves QUEUED -> RUNNING with the pid,
host and current step filled in, and ends SUCCEEDED/FAILED/CANCELLED with the
CLI's exit code. A caller whose tool call cannot wait minutes (an MCP host, a
script under a timeout) polls `status --wait` instead of holding the run open.

Liveness is judged only for jobs recorded on this host: a pid means nothing
from another machine, and a project folder on a shared drive must not be
marked FAILED by a second computer that merely cannot see the worker. When
the worker is gone and the record never finished, `reconcile` closes it as
FAILED with the worker's last output left in `run.log`/`worker.log`.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

from .store import Job, Project
from .util import now_iso, read_json

ACTIVE = ("QUEUED", "RUNNING")
TERMINAL = ("SUCCEEDED", "FAILED", "CANCELLED")
# CLI exit code for a finished job whose record carries none (one a worker
# died inside, or a cancelled one): a run that did not succeed is a run failure.
EXIT_BY_STATUS = {"SUCCEEDED": 0, "FAILED": 6, "CANCELLED": 6}


def host() -> str:
    return socket.gethostname()


def pid_alive(pid: int | None) -> bool:
    """Whether a process id exists on this machine. Windows reuses pids, so a
    `True` here only ever means "something runs under this id"; the record's
    own freshness (steps still landing) is what a caller should trust."""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


def _ours(job: Job) -> bool:
    return job.data.get("host") == host()


def alive(job: Job) -> bool | None:
    """True/False when this host can judge the worker, else None (unknown:
    a worker on another machine, or a record from before pids were kept)."""
    if job.data.get("status") not in ACTIVE:
        return False
    if not _ours(job) or not job.data.get("pid"):
        return None
    return pid_alive(job.data["pid"])


def reconcile(project: Project, job: Job) -> Job:
    """Close a record whose worker died without finishing it. Returns the
    (possibly reloaded) job. A record still being written by a live worker is
    reloaded first, so a finish that lands between our read and save is kept."""
    if job.data.get("status") not in ACTIVE or not _ours(job):
        return job
    pid = job.data.get("pid")
    if not pid or pid_alive(pid):
        return job
    try:
        fresh = Job.load(project, job.id)
    except Exception:  # noqa: BLE001 - the folder vanished; the caller's copy stands
        fresh = job
    if fresh.data.get("status") not in ACTIVE:
        return fresh
    fresh.data["status"] = "FAILED"
    fresh.data["current"] = None
    fresh.data["finished"] = now_iso()
    fresh.data["error"] = (f"worker process {pid} exited without finishing the job; "
                           "its last output is in run.log and worker.log in the job folder")
    fresh.log("worker exited without finishing (reconciled by status)")
    fresh.save()
    return fresh


# How long `wait` gives a worker whose job is already terminal to record its
# own exit code: the runner saves SUCCEEDED first and the CLI then saves the
# code (5 when a check failed), a few milliseconds to a second apart.
EXIT_CODE_GRACE = 10.0


def _settling(job: Job) -> bool:
    """A terminal job whose worker on this host is still running and has not
    recorded its exit code yet."""
    pid = job.data.get("pid")
    return (not isinstance(job.data.get("exit_code"), int) and _ours(job) and bool(pid)
            and pid_alive(pid))


def wait(project: Project, job_id: str, seconds: float) -> Job:
    """Poll a job until it finishes or `seconds` pass. Returns the latest record.
    A finished job is returned once its worker has recorded its exit code (or
    exited, or EXIT_CODE_GRACE passed), so the caller never reads a SUCCEEDED
    record whose real exit code is about to say a check failed."""
    job = Job.load(project, job_id)
    deadline = time.monotonic() + max(0.0, seconds)
    settle_until = None
    while True:
        job = reconcile(project, job)
        if job.data.get("status") in TERMINAL:
            if settle_until is None:
                settle_until = time.monotonic() + EXIT_CODE_GRACE
            if not _settling(job) or time.monotonic() >= settle_until:
                return job
        elif time.monotonic() >= deadline:
            return job
        time.sleep(0.25)
        try:
            job = Job.load(project, job_id)
        except Exception:  # noqa: BLE001 - a half-written record mid-save; keep polling the copy we have
            continue


def exit_code(job: Job) -> int:
    """The exit code a finished job reports: what its CLI process returned, or
    the code its outcome implies (a job status never lies about success)."""
    recorded = job.data.get("exit_code")
    if isinstance(recorded, int):
        return recorded
    return EXIT_BY_STATUS.get(job.data.get("status") or "", 6)


def kill_tree(pid: int) -> None:
    """Kill a worker and everything it started (Blender, ffmpeg, a Python
    runtime), never just the worker: an orphaned Blender would keep the GPU
    and hold the asset folder open."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    try:
        # Only signal the group when the worker leads it (detached workers
        # start their own session, so they do). Signalling a group the worker
        # merely belongs to would kill the caller's own process group too -
        # the test suite itself, when a record points at one of its children.
        if os.getpgid(pid) == pid:
            os.killpg(pid, 9)
        else:
            os.kill(pid, 9)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, 9)
        except (ProcessLookupError, PermissionError, OSError):
            pass


def cancel(project: Project, job: Job) -> tuple[bool, str]:
    """Stop a running job. Returns (cancelled, message): False with a reason
    when nothing was stopped (already finished, or a worker this machine
    cannot reach), so the caller can say which instead of guessing."""
    job = reconcile(project, job)
    status = job.data.get("status")
    if status in TERMINAL:
        return False, f"job {job.id} already finished ({status})"
    if not _ours(job) or not job.data.get("pid"):
        return False, (f"job {job.id} is {status} but its worker is not on this machine "
                       "(no pid recorded here); stop it where it runs, or wait for it to finish")
    if pid_alive(job.data["pid"]):
        kill_tree(job.data["pid"])
        for _ in range(40):
            if not pid_alive(job.data["pid"]):
                break
            time.sleep(0.1)
    # Reload and close it here: `reconcile` would call the killed worker a
    # crash (FAILED), erasing that this cancel is what stopped it. A worker
    # that caught the signal and finished by itself keeps its own outcome.
    try:
        fresh = Job.load(project, job.id)
    except Exception:  # noqa: BLE001 - the folder vanished; the copy we have stands
        fresh = job
    if fresh.data.get("status") not in TERMINAL:
        fresh.finish("CANCELLED", "cancelled by `assetforge cancel`")
    return True, f"job {job.id} cancelled"


def tail(job: Job, lines: int) -> list[str]:
    """The last `lines` of the job's run log: the step evidence a status poll
    cannot carry, without reading the whole log into every answer."""
    if lines <= 0:
        return []
    path = job.folder / "run.log"
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-lines:]


def summarize(project: Project, job: Job, asset=None, tail_lines: int = 0, load_asset: bool = True) -> dict:
    """The compact job view for agents and scripts: outcome, steps, counts and
    where the outputs are, without a manifest's worth of hashes. `asset` (the
    finished asset; loaded from the project unless `load_asset` is off) adds
    validation counts, output paths and the look checks still open."""
    counts: dict[str, int] = {}
    outputs: list[str] = []
    to_review: list[str] = []
    if load_asset and asset is None and job.data.get("status") in TERMINAL and job.data.get("asset"):
        # A polled job answers like a finished `run`: with what it made, not only that it ended.
        try:
            asset = project.asset(str(job.data["asset"]))
        except Exception:  # noqa: BLE001 - deleted since; the job record still stands
            asset = None
    if asset is not None:
        from . import review

        to_review = sorted({str(check["id"]) for check in review.open_checks(asset)})
        for item in asset.manifest.get("validation") or []:
            if isinstance(item, dict) and item.get("status"):
                counts[item["status"]] = counts.get(item["status"], 0) + 1
        primary = asset.manifest.get("primary") or {}
        for role in ("image", "mesh", "audio", "bundle", "page", "video"):
            if primary.get(role):
                outputs.append(primary[role])
        for item in asset.manifest.get("artifacts") or []:
            if item.get("role") in ("final", "bundle", "page", "video", "audio") and item.get("path") not in outputs:
                outputs.append(item["path"])
    view = {
        "schema": 1,
        "id": job.id,
        "recipe": job.data.get("recipe"),
        "status": job.data.get("status"),
        "done": job.data.get("status") in TERMINAL,
        "alive": alive(job),
        "detached": bool(job.data.get("detached")),
        "pid": job.data.get("pid"),
        "current": job.data.get("current"),
        **({"waiting": job.data["waiting"]} if job.data.get("waiting") and job.data.get("status") in ACTIVE else {}),
        "started": job.data.get("started"),
        "finished": job.data.get("finished"),
        "error": job.data.get("error"),
        "exit_code": job.data.get("exit_code"),
        "asset": asset.id if asset is not None else job.data.get("asset"),
        "steps": [{"name": step.get("name"), "status": step.get("status"),
                   **({"outcome": step["outcome"]} if step.get("outcome") else {}),
                   "detail": (step.get("detail") or "")[:200]} for step in job.data.get("steps") or []],
    }
    if counts:
        view["validation"] = counts
    if outputs:
        view["outputs"] = outputs[:12]
        if len(outputs) > 12:
            view["outputs_total"] = len(outputs)
    if to_review:
        view["to_review"] = to_review
    if tail_lines:
        view["log_tail"] = tail(job, tail_lines)
    view["next"] = _next(job, bool(to_review))
    return view


def _next(job: Job, looks_open: bool = False) -> list[str]:
    status = job.data.get("status")
    if status in ACTIVE:
        return [f"assetforge status {job.id} --wait 30 --json", f"assetforge cancel {job.id} --json"]
    if status == "FAILED":
        return [f"assetforge status {job.id} --tail 20 --json", "assetforge doctor --json"]
    if status == "SUCCEEDED" and job.data.get("asset"):
        target = job.data["asset"]
        look = [f"assetforge look {target} --json",
                f"assetforge review {target} --verdict pass|fail --by NAME --note TEXT --json"] if looks_open else []
        return [*look, f"assetforge validate {target} --json", f"assetforge inspect {target} --json"]
    return []


def spawn(project: Project, recipe_id: str, params: dict, argv: list[str], sources: dict | None = None) -> tuple[Job, int]:
    """Write a QUEUED record and start its worker. `argv` is the worker's
    `run ...` argument list (without `--job`, added here). Returns the job and
    the worker pid, recorded before this returns so a poll can judge liveness
    from the first moment."""
    job = Job.create(project, recipe_id, params, sources=sources, status="QUEUED")
    job.data["detached"] = True
    job.data["host"] = host()
    job.data["command"] = "assetforge " + " ".join(argv)
    job.save()
    env = dict(os.environ, PYTHONIOENCODING="utf-8", NO_COLOR="1", ASSETFORGE_JSON="1")
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        # Break away from the caller's job object when it allows it, so a host
        # that collects its process tree cannot take the worker with it.
        flags |= getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
    cmd = [sys.executable, "-P", "-m", "assetforge", *argv, "--job", job.id]
    with open(job.folder / "result.json", "ab") as result, open(job.folder / "worker.log", "ab") as log:
        try:
            proc = subprocess.Popen(cmd, cwd=str(project.root), env=env, stdin=subprocess.DEVNULL,
                                    stdout=result, stderr=log, close_fds=True, creationflags=flags,
                                    start_new_session=os.name != "nt")
        except OSError:
            if not flags:
                raise
            proc = subprocess.Popen(cmd, cwd=str(project.root), env=env, stdin=subprocess.DEVNULL,
                                    stdout=result, stderr=log, close_fds=True,
                                    creationflags=flags & ~getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000),
                                    start_new_session=os.name != "nt")
    job.data["pid"] = proc.pid
    job.save()
    job.log(f"detached worker started (pid {proc.pid}): {job.data['command']}")
    return job, proc.pid


def read_result(job: Job) -> dict | None:
    """A detached worker's own `--json` answer, once it has written one."""
    path = job.folder / "result.json"
    if not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None
