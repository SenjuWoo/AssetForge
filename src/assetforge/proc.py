"""Process ownership shared by every module that starts a program.

Two guarantees live here:

- `KillOnClose` puts a child (and every process it starts) in a Windows job
  object that ends them all when AssetForge exits for any reason, including a
  hard kill. Without it a killed AssetForge leaves Blender, a headless GIMP or
  a GPU server running.
- `stop_tree` ends a child together with its children, bounded in time.

On POSIX the equivalent of a job is a new session: `popen_options()` asks for
one and `kill_tree` signals the whole process group.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMIT_INFORMATION = 9


class KillOnClose:
    """A Windows job object that ends every process in it, children included,
    when its handle closes: on `close()`, or when AssetForge exits for any
    reason (closed chat, killed process). Does nothing elsewhere or when
    Windows refuses the job; `add` then returns False."""

    def __init__(self):
        self.handle = None
        self._kernel32 = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes

            class _Basic(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class _Io(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class _Extended(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _Io),
                            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel32.CreateJobObjectW(None, None)
            if not handle:
                return
            self._ctypes, self._info_type = ctypes, _Extended
            self._kernel32, self.handle = kernel32, handle
            if not self._set_flags(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE):
                kernel32.CloseHandle(handle)
                self._kernel32, self.handle = None, None
        except (OSError, AttributeError, ValueError):
            self.handle = None

    def _set_flags(self, flags: int) -> bool:
        info = self._info_type()
        info.BasicLimitInformation.LimitFlags = flags
        return bool(self._kernel32.SetInformationJobObject(
            self.handle, _EXTENDED_LIMIT_INFORMATION, self._ctypes.byref(info), self._ctypes.sizeof(info)))

    def add(self, proc) -> bool:
        """Put a started subprocess.Popen in the job. Its later children join
        the job by inheritance. False when there is no job or the process is
        not a real one (a test double)."""
        if not self.handle:
            return False
        try:
            process = int(getattr(proc, "_handle"))
            return bool(self._kernel32.AssignProcessToJobObject(self.handle, process))
        except (AttributeError, TypeError, ValueError, OSError):
            return False

    def terminate(self, code: int = 1) -> bool:
        """End every process in the job now."""
        if not self.handle:
            return False
        return bool(self._kernel32.TerminateJobObject(self.handle, code))

    def active(self) -> int | None:
        """How many processes in the job are still running (None when unknown)."""
        if not self.handle:
            return None
        try:
            from ctypes import wintypes

            class _Accounting(self._ctypes.Structure):
                _fields_ = [("TotalUserTime", self._ctypes.c_int64), ("TotalKernelTime", self._ctypes.c_int64),
                            ("ThisPeriodTotalUserTime", self._ctypes.c_int64),
                            ("ThisPeriodTotalKernelTime", self._ctypes.c_int64),
                            ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                            ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

            info = _Accounting()
            query = self._kernel32.QueryInformationJobObject
            query.argtypes = [wintypes.HANDLE, self._ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID]
            if not query(self.handle, 1, self._ctypes.byref(info), self._ctypes.sizeof(info), None):
                return None
            return int(info.ActiveProcesses)
        except (OSError, AttributeError, ValueError, TypeError):
            return None

    def end_and_wait(self, timeout: float = 10.0) -> None:
        """End whatever is still in the job and wait (bounded) until it is gone,
        so its open files and working folders are released when this returns."""
        if not self.handle:
            return
        import time

        if self.active():
            self.terminate()
            deadline = time.monotonic() + timeout
            while (self.active() or 0) > 0 and time.monotonic() < deadline:
                time.sleep(0.05)

    def release(self) -> None:
        """Close the job without ending what is still in it. Used after a
        child finished normally: a program it started on purpose to outlive
        it (a server it launched detached) keeps running, as before jobs."""
        if self.handle:
            with contextlib.suppress(Exception):
                self._set_flags(0)
        self.close()

    def close(self) -> None:
        if self.handle:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


CREATE_SUSPENDED = 0x00000004


def _resume(proc) -> bool:
    """Resume every thread of a process started with CREATE_SUSPENDED."""
    try:
        import ctypes

        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
        ntdll.NtResumeProcess.restype = ctypes.c_long
        return ntdll.NtResumeProcess(ctypes.c_void_p(int(proc._handle))) == 0
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def popen_in_job(args, **kwargs):
    """subprocess.Popen(args, **kwargs) whose whole process tree belongs to a
    new KillOnClose job: (process, job). On Windows the child starts suspended
    and runs only once it is in the job, so a launcher that spawns its real
    program at once (a venv python.exe, cmd.exe) cannot slip a grandchild out
    before the job holds it. Elsewhere the child gets its own session."""
    job = KillOnClose()
    if os.name == "nt" and job.handle:
        flags = kwargs.pop("creationflags", 0)
        try:
            child = subprocess.Popen(args, creationflags=flags | CREATE_SUSPENDED, **kwargs)
        except BaseException:
            job.close()
            raise
        job.add(child)
        if not hasattr(child, "_handle"):
            # A test double: nothing was started, nothing to resume.
            return child, job
        if not _resume(child):
            # Never leave a suspended child behind: end it and say why.
            with contextlib.suppress(OSError):
                child.kill()
            with contextlib.suppress(Exception):
                child.communicate(timeout=5)
            job.close()
            raise OSError("the started process could not be resumed after joining its job object")
        return child, job
    try:
        child = subprocess.Popen(args, **kwargs, **popen_options())
    except BaseException:
        job.close()
        raise
    job.add(child)
    return child, job


def popen_options() -> dict:
    """Popen keyword arguments that let `kill_tree` reach every descendant:
    a new session on POSIX (one process group to signal). Windows needs no
    flag; the job object does that work."""
    return {} if os.name == "nt" else {"start_new_session": True}


def _own_group(proc) -> bool:
    try:
        return os.getpgid(proc.pid) == proc.pid
    except (AttributeError, OSError):
        return False


def kill_tree(proc, job: KillOnClose | None = None, timeout: float = 30.0) -> None:
    """End a child and everything it started, now. The tree is walked while
    the root still lives, so the root is killed last."""
    if os.name == "nt":
        if job is not None and job.terminate():
            return
        if proc.poll() is None:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                               timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    elif _own_group(proc):
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        proc.kill()


def stop_tree(proc, wait: float = 15.0, kill_timeout: float = 30.0) -> None:
    """End a program AssetForge started, with its children: `taskkill /T /F`
    on Windows (bounded by `kill_timeout`), SIGTERM to its process group
    elsewhere; then wait up to `wait` seconds, and kill outright if it is
    still there. Never raises for a process that will not die."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           timeout=kill_timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    elif _own_group(proc):
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGTERM)
    else:
        with contextlib.suppress(OSError):
            proc.terminate()
    try:
        proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        kill_tree(proc, timeout=kill_timeout)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=wait)
