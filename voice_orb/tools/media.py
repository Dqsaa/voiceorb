"""Media tools: press the keyboard media keys (works with Spotify, YouTube in a browser, etc.)."""

import ctypes

from voice_orb.tools import tool

# Windows virtual-key codes for the media keys
MEDIA_KEYS = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
}
KEYEVENTF_KEYUP = 0x2


@tool(
    "Control whatever music or video is playing, like pressing the keyboard media keys.",
    {"action": {"type": "string", "enum": list(MEDIA_KEYS),
                "description": "play_pause, next, previous, or stop"}},
)
def media_control(action):
    if action not in MEDIA_KEYS:
        return f"Unknown action '{action}'. Use one of: {', '.join(MEDIA_KEYS)}"
    key = MEDIA_KEYS[action]
    user32 = ctypes.windll.user32
    user32.keybd_event(key, 0, 0, 0)                # press
    user32.keybd_event(key, 0, KEYEVENTF_KEYUP, 0)  # release
    return f"Pressed {action.replace('_', '/')}."
