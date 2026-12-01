"""
All VoiceOrb settings in one place.

Settings marked (.env) can be changed in the .env file without touching code.
The packaged app reads dist\\VoiceOrb\\.env. Running from source (and on the
Raspberry Pi) reads .env in the project root.

Defaults differ by platform: Windows keeps the desktop orb with push-to-talk;
Linux (the Pi) defaults to a fullscreen kiosk with a wake word.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

APP_NAME = "VoiceOrb"
WINDOWS = sys.platform == "win32"

# ---- Paths ----
FROZEN = getattr(sys, "frozen", False)  # True when running as the PyInstaller .exe
ROOT_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT_DIR / "models"  # the Piper voice (setup.sh downloads it)
if WINDOWS:
    DATA_DIR = Path(os.getenv("LOCALAPPDATA", str(ROOT_DIR))) / APP_NAME
else:  # only the single-instance lock lives here: keep it in RAM, not on the SD card
    DATA_DIR = Path(os.getenv("XDG_RUNTIME_DIR", "/tmp")) / "voiceorb"
LOG_FILE = DATA_DIR / "voiceorb.log"  # only used when there's no console (the Windows .exe)
ENV_FILE = ROOT_DIR / ".env"

# Load .env by its full path: when VoiceOrb starts from a shortcut, at login or
# from systemd, the current folder isn't the app folder.
load_dotenv(ENV_FILE)


def _flag(name, default):
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


# Kiosk mode (Raspberry Pi touchscreen): the orb fills the screen on black, no cursor,
# no dragging, speech bubble along the bottom. (.env) KIOSK=1 / KIOSK=0.
KIOSK = _flag("KIOSK", "0" if WINDOWS else "1")

# ---- Claude ----
API_KEY = os.getenv("ANTHROPIC_API_KEY")                    # (.env) required
MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")       # (.env) cheap + fast; good for voice
MAX_TOKENS = 4096        # plenty for a short spoken reply (plus its thinking)
EFFORT = "low"           # faster, cheaper answers
MAX_HISTORY_TURNS = 6    # how many past question/answer pairs to remember
MAX_TOOL_ROUNDS = 5      # safety limit so one question can't loop forever
_DEVICE = ("running on the user's Windows laptop" if WINDOWS
           else "running on a small speaker with a touchscreen (a Raspberry Pi) in the user's room")
SYSTEM_PROMPT = (
    f"You are a voice assistant {_DEVICE}. "
    "Your replies are spoken aloud, so answer in 1-2 short sentences of plain "
    "text with no markdown, lists, or emojis. Use your tools when they help."
)

# ---- Speech-to-text ----
# (.env) Windows: "base". The Pi: "base.en" (English-only is faster and more accurate);
# "tiny.en" is lighter still but makes more mistakes from across the room.
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base" if WINDOWS else "base.en")
# CPU threads for transcription. 0 = all cores. The Pi: 4 (all its cores). Once the
# Minecraft server runs on it too, set WHISPER_THREADS=2. (.env)
WHISPER_THREADS = int(os.getenv("WHISPER_THREADS", "0" if WINDOWS else "4"))
SAMPLE_RATE = 16000                                  # Whisper expects 16 kHz mono audio

# ---- Text-to-speech ----
# Windows: the built-in SAPI voice. Linux: Piper (a local neural voice).
TTS_RATE = 185        # Windows voice speed, words per minute
TTS_VOICE_INDEX = 0   # Windows voice: 0 is usually "David" (male), 1 is usually "Zira" (female)
PIPER_VOICE = os.getenv("PIPER_VOICE", str(MODELS_DIR / "en_US-lessac-medium.onnx"))  # (.env)

# ---- Smart plugs (TP-Link Tapo / Kasa, controlled on your local Wi-Fi) ----
TAPO_USERNAME = os.getenv("TAPO_USERNAME", "")  # (.env) your TP-Link / Tapo account email
TAPO_PASSWORD = os.getenv("TAPO_PASSWORD", "")  # (.env) your TP-Link / Tapo account password
# Spoken name -> IP address. To add a plug: put FAN_IP=... in .env and add "fan": os.getenv("FAN_IP").
PLUGS = {name: ip for name, ip in {
    "desk light": os.getenv("DESK_LIGHT_IP"),  # (.env)
}.items() if ip}

# ---- Wake-on-LAN (turn on your PC) ----
PC_MAC = os.getenv("PC_MAC", "")                          # (.env) the PC's wired network card
WOL_BROADCAST = os.getenv("WOL_BROADCAST", "255.255.255.255")  # (.env) Windows only; rarely needs changing
WOL_INTERFACE = os.getenv("WOL_INTERFACE", "eth0")  # (.env) Pi: the port cabled to the PC (never Wi-Fi)
# "Shut down my PC": a small listener on the PC (scripts/windows/) takes the command over the
# cable. setup.sh gives the Pi's end 192.168.77.1; the PC's installer gives the PC 192.168.77.2.
PC_IP = os.getenv("PC_IP", "192.168.77.2")                  # (.env)
PC_SHUTDOWN_PORT = int(os.getenv("PC_SHUTDOWN_PORT", "47800"))  # (.env)
PC_SHUTDOWN_SECRET = os.getenv("PC_SHUTDOWN_SECRET", "")    # (.env) printed by the PC's installer

# ---- Talking ----
PTT_KEY = os.getenv("PTT_KEY", "f9").lower()  # (.env) Windows push-to-talk key (a pynput Key name)
# Wake word (openWakeWord). A built-in name (hey_jarvis, alexa, hey_mycroft, hey_rhasspy)
# or a path to your own .onnx model. Empty = off. (.env) Default: on for the Pi, off on Windows.
WAKE_WORD = os.getenv("WAKE_WORD", "" if WINDOWS else "hey_jarvis").strip()
WAKE_THRESHOLD = float(os.getenv("WAKE_THRESHOLD", "0.5"))  # (.env) higher = fewer false wakes
# Mic sensitivity for silence detection, the orb, and the wake word. Raise it (e.g. 3)
# if you talk from across the room and it stops listening too early. (.env)
MIC_GAIN = float(os.getenv("MIC_GAIN", "1" if WINDOWS else "3"))
# Click/tap-to-talk and wake word stop recording automatically:
# mic level (0..1) that counts as "you're talking", at least. It also adapts: anything under
# 3x the room's background noise counts as quiet, so a fan can't keep it recording. (.env)
SPEECH_LEVEL = float(os.getenv("SPEECH_LEVEL", "0.12"))
SILENCE_SECONDS = float(os.getenv("SILENCE_SECONDS", "0.8"))  # (.env) ...stop this long after you go quiet
NO_SPEECH_TIMEOUT = 6.0    # ...or if you never say anything
MAX_RECORD_SECONDS = 20.0  # ...and never record longer than this

# ---- Screen dimming (kiosk only) ----
DIM_AFTER_MINUTES = float(os.getenv("DIM_AFTER_MINUTES", "3"))  # (.env) dim after this long idle
NIGHT_HOURS = os.getenv("NIGHT_HOURS", "22-7")  # (.env) "start-end" (24 h): dims after 20 s idle; "" = off
DIM_LEVEL = float(os.getenv("DIM_LEVEL", "0.12"))  # (.env) brightness when dimmed, 0..1 (0 = off)
