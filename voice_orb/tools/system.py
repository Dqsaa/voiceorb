"""
System tools: set the volume and tell the time (everywhere); open apps and
lock the screen (Windows only, so Claude isn't offered them on the Pi).
"""

import ctypes
import os
import re
import subprocess
from datetime import datetime

from voice_orb import config
from voice_orb.tools import tool


@tool(
    "Set the system master volume.",
    {"level": {"type": "integer", "description": "Volume from 0 to 100"}},
)
def set_volume(level):
    level = max(0, min(100, int(level)))  # clamp into 0..100
    if config.WINDOWS:
        volume = get_volume_control()
        volume.SetMute(0, None)  # unmute
        volume.SetMasterVolumeLevelScalar(level / 100, None)  # takes 0.0 - 1.0
    else:
        _linux_volume(level)
    return f"Volume set to {level}%."


def current_volume():
    """The volume now, 0-100 (used by the self-test)."""
    if config.WINDOWS:
        return round(get_volume_control().GetMasterVolumeLevelScalar() * 100)
    return _linux_volume(None)


def _linux_volume(level):
    """Set (level 0-100) or read (level None) the volume: PipeWire's wpctl, else ALSA's amixer."""
    try:
        if level is not None:
            subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level / 100:.2f}"], check=True)
            subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], check=True)
            return level
        out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                             check=True, capture_output=True, text=True).stdout  # "Volume: 0.40"
        return round(float(out.split()[1]) * 100)
    except (OSError, subprocess.CalledProcessError):  # no PipeWire: plain ALSA
        if level is not None:
            subprocess.run(["amixer", "-q", "sset", "Master", f"{level}%", "unmute"], check=True)
            return level
        out = subprocess.run(["amixer", "sget", "Master"], check=True, capture_output=True, text=True).stdout
        return int(re.search(r"\[(\d+)%\]", out).group(1))


def get_volume_control():
    """Get the Windows speaker volume interface via pycaw."""
    from pycaw.pycaw import AudioUtilities

    speakers = AudioUtilities.GetSpeakers()
    # Newer pycaw versions expose .EndpointVolume directly; older ones need Activate().
    if hasattr(speakers, "EndpointVolume"):
        return speakers.EndpointVolume
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


@tool("Get the current local date and time.")
def get_time():
    # e.g. "Monday, November 09, 2026 at 01:45 PM"
    return datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")


if config.WINDOWS:
    # Friendly name -> what to launch. os.startfile() works like double-clicking,
    # so it accepts program names registered with Windows ("chrome", "notepad")
    # and app URIs ("spotify:"). Add your own apps here.
    APPS = {
        "chrome": "chrome",
        "edge": "msedge",
        "notepad": "notepad",
        "calculator": "calc",
        "file explorer": "explorer",
        "explorer": "explorer",
        "spotify": "spotify:",
        "settings": "ms-settings:",
        "task manager": "taskmgr",
        "paint": "mspaint",
    }

    @tool(
        "Open an application on the user's Windows PC. "
        f"Known apps: {', '.join(APPS)}.",
        {"name": {"type": "string", "description": "Friendly app name, e.g. 'chrome'"}},
    )
    def open_app(name):
        key = name.lower().strip()
        if key not in APPS:
            # is_error isn't needed here: Claude can read this and tell the user.
            return f"I don't know an app called '{name}'. Known apps: {', '.join(APPS)}"
        try:
            os.startfile(APPS[key])
        except OSError:
            raise RuntimeError(f"'{name}' doesn't seem to be installed")
        return f"Opened {name}."

    @tool("Lock the Windows screen (the user will need to sign back in).")
    def lock_screen():
        ok = ctypes.windll.user32.LockWorkStation()
        if not ok:
            raise RuntimeError("Windows refused to lock the screen")
        return "Screen locked."
