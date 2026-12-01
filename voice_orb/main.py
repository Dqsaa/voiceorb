"""
VoiceOrb - the entry point.

    python -m voice_orb.main              the desktop app (orb + tray icon)
    python -m voice_orb.main --text       chat by typing in the terminal (no mic or orb needed)
    python -m voice_orb.main --selftest   quick health check of every part

Talk to the app: hold F9 (push-to-talk), or click the orb, speak, and it stops
by itself when you go quiet (or click again).
Right-click the orb or the tray icon for: Show/Hide, Mute mic, Start with Windows, Quit.

THREADS
-------
- Main thread: Qt. Draws the orb and handles clicks. Must never block.
- Worker thread: runs core.assistant.Assistant (record, transcribe, Claude,
  speak). It reports back ONLY through a Qt signal, which Qt delivers on the
  main thread, so the worker never touches a widget directly.
"""

import argparse
import ctypes
import importlib
import os
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    import winreg

# Must be set before numpy / Whisper load (measured on a 16-core PC):
# numpy's math library otherwise reserves a buffer per core (~480 MB we never use),
# and Whisper's threads otherwise spin ~0.5 CPU-seconds after every transcription.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

if not __package__:  # started as a file (pythonw voice_orb\main.py, the .exe), not with -m
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from voice_orb import config  # noqa: E402

if sys.stdout is None or sys.stderr is None:
    # pythonw / the .exe have no console, so send output to a log file instead.
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    sys.stdout = sys.stderr = open(config.LOG_FILE, "a", encoding="utf-8", buffering=1)

from PySide6.QtCore import QLockFile, QObject, QSettings, QThread, QTimer, Signal, Slot  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

from voice_orb.core.assistant import Assistant  # noqa: E402
from voice_orb.ui.orb import SpeechBubble, create_orb, orb_icon, place_bottom_right  # noqa: E402


# ---------------------------------------------------------------------------
# Start with Windows (a value under HKCU\...\Run in the registry)
# ---------------------------------------------------------------------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command():
    """The command Windows should run at login."""
    if config.FROZEN:
        return f'"{sys.executable}"'
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # no console window
    return f'"{pythonw}" "{Path(__file__).resolve()}"'


def autostart_enabled():
    if not config.WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, config.APP_NAME)
            return True
    except FileNotFoundError:
        return False


def set_autostart(enabled):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, config.APP_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, config.APP_NAME)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------------------
# The desktop app
# ---------------------------------------------------------------------------
class Worker(QThread):
    """Runs the Assistant on a background thread and forwards its events as a Qt signal."""
    event = Signal(str, object)  # (kind, value) - see core/assistant.py

    def __init__(self):
        super().__init__()
        self.assistant = Assistant(self.event.emit)

    def run(self):
        self.assistant.run()


class VoiceOrbApp(QObject):
    # Making this a QObject means the worker's signal runs on_event() on the
    # main thread, where touching widgets is allowed.

    def __init__(self, qt_app):
        super().__init__()
        self.qt_app = qt_app
        self.settings = QSettings(config.APP_NAME, config.APP_NAME)  # remembers the orb position
        self._last_you = None

        self.orb = create_orb()
        # kiosk: the bubble is drawn inside the fullscreen orb, along the bottom
        self.bubble = SpeechBubble(self.orb if config.KIOSK else None)
        self.bubble.attach_to(self.orb)
        if not config.KIOSK:
            self._restore_position()

        self.worker = Worker()
        self.assistant = self.worker.assistant
        self.worker.event.connect(self.on_event)
        self.orb.clicked.connect(lambda: self.assistant.request("click"))
        self.orb.moved.connect(self.on_moved)

        self._build_menu()
        self.orb.menu_requested.connect(self.menu.popup)
        self.tray = QSystemTrayIcon(orb_icon(), self)
        self.tray.setToolTip(config.APP_NAME)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():  # a Pi kiosk may have no tray
            self.tray.show()

        self._show_orb()
        self.worker.start()

    def _show_orb(self):
        self.orb.showFullScreen() if config.KIOSK else self.orb.show()

    def _build_menu(self):
        self.menu = QMenu()
        self.show_action = QAction("Hide orb", self, triggered=self.toggle_visible)
        self.mute_action = QAction("Mute mic", self, checkable=True, toggled=self.set_muted)
        self.menu.addAction(self.show_action)
        self.menu.addAction(self.mute_action)
        if config.WINDOWS:  # the Pi starts VoiceOrb with a systemd service instead
            self.autostart_action = QAction("Start with Windows", self, checkable=True)
            self.autostart_action.setChecked(autostart_enabled())
            self.autostart_action.toggled.connect(self.on_autostart_toggled)
            self.menu.addAction(self.autostart_action)
        quit_action = QAction("Quit", self, triggered=self.quit)
        self.menu.addSeparator()
        self.menu.addAction(quit_action)

    def _restore_position(self):
        pos = self.settings.value("orb_pos")
        screen = self.qt_app.screenAt(pos) if pos is not None else None
        if screen is not None:  # still on a connected monitor
            self.orb.move(pos)
        else:
            place_bottom_right(self.orb)

    # ---- events from the assistant ----
    @Slot(str, object)
    def on_event(self, kind, value):
        handler = {
            "state": self.on_state,
            "level": self.orb.set_level,
            "heard": self.on_heard,
            "replied": self.on_replied,
            "notice": self.on_notice,
            "failed": self.on_failed,
            "word": self.orb.kick,
            "voice": self.orb.set_voice,
            "crashed": self.on_crashed,
        }[kind]
        handler(value)

    def on_state(self, state):
        self.orb.set_state(state)
        if state == "idle":
            self.bubble.fade_later()

    def on_heard(self, text):
        self._last_you = text
        if self.orb.isVisible():
            self.bubble.show_message(text, "...")

    def on_replied(self, reply):
        self.orb.wake()
        if self.orb.isVisible():
            self.bubble.show_message(self._last_you, reply)

    def on_notice(self, text):
        self.orb.wake()
        if self.orb.isVisible():
            self.bubble.show_message(None, text)
            self.bubble.fade_later()

    def on_crashed(self, message):
        """The assistant thread died. Under systemd (the Pi), exit so the service restarts us."""
        self.on_failed(message)
        if os.getenv("INVOCATION_ID"):  # systemd sets this for the processes it starts
            print("Exiting so systemd restarts VoiceOrb.")
            QTimer.singleShot(3000, lambda: self.qt_app.exit(1))  # leave the message up briefly

    def on_failed(self, message):
        self.orb.flash_error()
        if message:
            print("Error:", message)
            if self.orb.isVisible():
                self.bubble.show_message(None, message)
                self.bubble.fade_later(8000)
            else:
                self.tray.showMessage(config.APP_NAME, message, QSystemTrayIcon.Warning)

    # ---- menu / tray actions ----
    def on_moved(self):
        self.bubble.reposition()
        self.settings.setValue("orb_pos", self.orb.pos())

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:  # left click on the tray icon
            self.toggle_visible()

    def toggle_visible(self):
        if self.orb.isVisible():
            self.orb.hide()
            self.bubble.hide()
            self.show_action.setText("Show orb")
        else:
            self._show_orb()
            self.orb.raise_()
            self.show_action.setText("Hide orb")

    def set_muted(self, muted):
        self.assistant.set_muted(muted)
        self.orb.set_muted(muted)
        self.tray.setToolTip(f"{config.APP_NAME} (mic muted)" if muted else config.APP_NAME)

    def on_autostart_toggled(self, enabled):
        try:
            set_autostart(enabled)
            self.on_notice("Will start with Windows." if enabled else "Won't start with Windows.")
        except OSError as e:
            self.on_failed(f"Couldn't change the startup setting: {e}")

    def quit(self):
        self.tray.hide()
        self.orb.hide()
        self.bubble.hide()
        self.assistant.request("quit")
        # If it's in the middle of speaking, give it a moment, then force exit.
        if not self.worker.wait(5000):
            print("Worker didn't stop in time; forcing exit.")
            os._exit(0)
        self.qt_app.quit()


def already_running():
    """Only one VoiceOrb at a time: a named mutex on Windows, a lock file elsewhere."""
    global _instance_lock  # keep a reference so the lock lives as long as the app
    if config.WINDOWS:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _instance_lock = kernel32.CreateMutexW(None, False, "Local\\VoiceOrbSingleInstance")
        return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _instance_lock = QLockFile(str(config.DATA_DIR / "voiceorb.lock"))  # freed automatically if we crash
    return not _instance_lock.tryLock(100)


def run_app():
    if already_running():
        print("VoiceOrb is already running.")
        return
    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)  # hiding the orb shouldn't quit
    qt_app.setWindowIcon(orb_icon())
    controller = VoiceOrbApp(qt_app)
    # Ctrl+C in the terminal. Python only notices it when it runs Python code, which the
    # orb's animation does several times a second (no extra wake-up timer needed).
    import signal
    signal.signal(signal.SIGINT, lambda *_: controller.quit())
    sys.exit(qt_app.exec())


# ---------------------------------------------------------------------------
# Text mode and self-test
# ---------------------------------------------------------------------------
def text_mode(mute):
    """Chat with Claude by typing (no mic or orb). Replies are spoken unless mute."""
    from voice_orb.audio.speaker import speak
    from voice_orb.core.brain import Brain

    try:
        brain = Brain()
    except RuntimeError as e:
        print("Error:", e)
        return
    print(f"Text chat with {config.MODEL}. Type 'quit' to exit.")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("quit", "exit"):
            break
        if text:
            reply = brain.ask(text)
            print("Assistant:", reply)
            if not mute:
                speak(reply)


def self_test():
    """Quietly checks the parts that most often break after packaging."""
    import numpy as np
    if config.WINDOWS:
        import comtypes
        comtypes.CoInitialize()
    app = QApplication(sys.argv)  # noqa: F841 - the OpenGL check needs one
    noise = np.random.default_rng(0).normal(0, 0.01, config.SAMPLE_RATE).astype(np.float32)
    # Each check imports what it needs, so one broken library fails one line, not all.
    checks = {
        "text-to-speech voices": lambda: importlib.import_module("voice_orb.audio.speaker").voice_names(),
        "GPU orb (OpenGL shader)": lambda: (importlib.import_module("voice_orb.ui.orb").render_orb_image(16),
                                            importlib.import_module("voice_orb.ui.orb")._gl_works)[1],
        "volume control": lambda: f"{importlib.import_module('voice_orb.tools.system').current_volume()}%",
        "wake word": lambda: (config.WAKE_WORD and importlib.import_module('voice_orb.audio.wakeword').WakeWord(lambda: None).model.models.keys()) or 'off',
        "microphone": lambda: importlib.import_module("voice_orb.audio.recorder").check_microphone(),
        "whisper + VAD": lambda: repr(importlib.import_module("voice_orb.audio.transcriber").Transcriber().transcribe(noise)),
        "tools": lambda: list(importlib.import_module("voice_orb.tools").TOOLS),
        "API key present": lambda: bool(config.API_KEY),
        "smart plugs (read only)": lambda: [importlib.import_module("voice_orb.tools.home")._control(name, None)
                                            for name in config.PLUGS] or "none set up",
    }
    for name, check in checks.items():
        try:
            print(f"[OK]   {name}: {check()}")
        except Exception as e:
            print(f"[FAIL] {name}: {e!r}")


def main():
    parser = argparse.ArgumentParser(description="VoiceOrb - Claude voice assistant")
    parser.add_argument("--text", action="store_true", help="type instead of speaking (terminal)")
    parser.add_argument("--mute", action="store_true", help="with --text: don't speak replies")
    parser.add_argument("--selftest", action="store_true", help="check every part and exit")
    args = parser.parse_args()

    print(f"\n--- VoiceOrb {time.ctime()} (dir: {config.ROOT_DIR}) ---")
    if args.selftest:
        self_test()
    elif args.text:
        text_mode(args.mute)
    else:
        run_app()


if __name__ == "__main__":
    main()
