"""
Measure VoiceOrb's CPU and memory use (the built .exe).

    python scripts\\measure.py

Quit any running VoiceOrb first. This starts dist\\VoiceOrb\\VoiceOrb.exe, lets it
load, measures it idle, then measures again while you hold F9 (or click the orb)
and talk. Then it closes the app.

CPU is counted in CPU cycles: Task Manager's CPU column samples every ~15.6 ms
and misses short bursts like one animation frame, so it under-reports.
"""

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time
from pathlib import Path

EXE = Path(__file__).resolve().parents[1] / "dist" / "VoiceOrb" / "VoiceOrb.exe"
k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
k32.OpenProcess.restype = wt.HANDLE
k32.QueryProcessCycleTime.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_ulonglong)]
k32.GetCurrentProcess.restype = wt.HANDLE
psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]


class MemoryCounters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [(name, ctypes.c_size_t) for name in (
        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
        "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
        "PrivateUsage")]


def cycles(handle):
    c = ctypes.c_ulonglong()
    k32.QueryProcessCycleTime(handle, ctypes.byref(c))
    return c.value


def core_hz():
    """CPU cycles one busy core runs per second (measured, since clock speed varies)."""
    me = k32.GetCurrentProcess()
    c0, t0 = cycles(me), time.perf_counter()
    while time.perf_counter() - t0 < 0.3:
        pass
    return (cycles(me) - c0) / (time.perf_counter() - t0)


def cpu_percent(handle, seconds, hz):
    c0, t0 = cycles(handle), time.perf_counter()
    time.sleep(seconds)
    return 100 * (cycles(handle) - c0) / hz / (time.perf_counter() - t0)


def memory_mb(handle):
    m = MemoryCounters()
    m.cb = ctypes.sizeof(m)
    psapi.GetProcessMemoryInfo(handle, ctypes.byref(m), m.cb)
    return m.WorkingSetSize / 2**20, m.PrivateUsage / 2**20


def report(label, pct):
    print(f"{label} CPU: {pct:.1f}% of one core ({pct / os.cpu_count():.2f}% of the whole CPU)")


if __name__ == "__main__":
    if not EXE.exists():
        sys.exit(f"Not built yet: run .\\scripts\\build.ps1 first ({EXE} is missing).")
    app = subprocess.Popen([str(EXE)])
    handle = k32.OpenProcess(0x1000 | 0x0010, False, app.pid)  # query info + read memory stats
    print("Starting VoiceOrb and waiting 25 s for it to load...")
    time.sleep(25)
    if app.poll() is not None:
        sys.exit("VoiceOrb closed right away. Is another copy running? Quit it from the tray first.")
    try:
        hz = core_hz()
        report("Idle  ", cpu_percent(handle, 15, hz))
        working, private = memory_mb(handle)
        print(f"Memory: {working:.0f} MB in use (working set), {private:.0f} MB private")
        input("\nPress Enter, then hold F9 (or click the orb) and talk for ~10 seconds...")
        report("Active", cpu_percent(handle, 15, hz))
    finally:
        app.terminate()
