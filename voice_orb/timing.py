"""
Timing logs: one "[timing] ..." line per stage, so you can see where a voice command spends its time.

    Pi:       journalctl --user-unit voiceorb -g timing -n 40
    Windows:  findstr timing %LOCALAPPDATA%\\VoiceOrb\\voiceorb.log
"""

import time


def now():
    return time.perf_counter()


def log(label, start, extra=""):
    """Print '[timing] label: 1.23s  extra' (seconds since start)."""
    print(f"[timing] {label}: {time.perf_counter() - start:.2f}s{'  ' + extra if extra else ''}", flush=True)
