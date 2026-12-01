"""
The assistant pipeline: push-to-talk / click / wake word -> record -> transcribe -> Claude -> speak.

Plain Python, no UI code. Assistant.run() is meant to run on a background
thread. It reports what's happening through ONE callback, on_event(kind, value):

    "state"    "idle" / "listening" / "thinking" / "speaking"
    "level"    mic volume 0..1 while listening
    "heard"    what you said
    "replied"  Claude's answer
    "notice"   short status text
    "failed"   error text ("" = just flash red; the reply explains)
    "word"     text-to-speech started a word (Windows voice; the orb pulses with it)
    "voice"    loudness 0..1 of the speech as it plays (Piper on the Pi; the orb follows it)
    "crashed"  the assistant stopped working (main.py exits so systemd restarts it on the Pi)

The desktop app (main.py) turns these into Qt signals. Other threads control
it with request("start" | "stop" | "click" | "wake" | "cancel" | "quit") and set_muted().
"""

import queue
import time
import traceback

from voice_orb import config, timing


class Assistant:
    def __init__(self, on_event):
        self._emit = on_event
        self._commands = queue.Queue()  # thread-safe, like Java's BlockingQueue
        self.muted = False
        self.brain = None
        self.mic_ok = False
        self._recording = False
        self._click_mode = False
        self._ptt_held = False
        self._last_level_emit = 0.0
        self._heard_sound = False
        self._rec_start = self._last_loud = 0.0
        self._answer_start = None
        self._smooth = None     # mic level, smoothed over ~30 ms
        self._floor = 1.0       # quietest smoothed level so far: the room's background noise
        self._stt_error = None  # why speech recognition isn't available, if it isn't
        self._listener = None  # Windows push-to-talk key listener
        self._wake = None      # wake word listener (runs only while idle)

    # ---- thread-safe methods the UI (or pynput) can call ----
    def request(self, command):
        self._commands.put(command)

    def set_muted(self, muted):
        self.muted = muted
        if muted:
            self.request("cancel")  # drop a recording that's in progress
        self.request("rearm")       # the wake word stops listening while muted

    # ---- runs on the background thread ----
    def run(self):
        # Speech (SAPI) and pycaw (volume) use Windows COM, which has to be
        # initialised on every thread that uses it.
        if config.WINDOWS:
            import comtypes
            comtypes.CoInitialize()
        try:
            self._setup()
            self._loop()
        except Exception as e:
            traceback.print_exc()
            self._emit("crashed", f"The assistant crashed: {e}")
        finally:
            if self._listener:
                self._listener.stop()
            if self._wake:
                self._wake.stop()
            if self._recording:
                self.recorder.stop()
            if config.WINDOWS:
                comtypes.CoUninitialize()

    def _setup(self):
        self._emit("state", "thinking")
        self._emit("notice", "Warming up...")

        # Heavy imports here, so the orb appears instantly.
        from voice_orb.audio.recorder import MicError, Recorder, check_microphone
        from voice_orb.audio.speaker import SpeechQueue
        from voice_orb.audio.transcriber import Transcriber
        from voice_orb.core.brain import Brain
        self._MicError = MicError
        # The voice is loaded once, on its own thread, so replies start instantly.
        self._speech = SpeechQueue(on_word=lambda: self._emit("word", None),
                                   on_level=lambda level: self._emit("voice", level),
                                   on_start=self._on_speech_start)

        try:
            self.brain = Brain()
        except RuntimeError as e:  # missing API key
            self._emit("failed", f"{e}\n(.env goes in {config.ROOT_DIR})")

        try:
            print("Microphone:", check_microphone())
            self.mic_ok = True
        except MicError as e:
            self._emit("failed", str(e))

        self.transcriber = None
        if self.mic_ok:
            try:
                self.transcriber = Transcriber()
            except RuntimeError as e:  # e.g. a new WHISPER_MODEL that can't be downloaded
                self._stt_error = str(e)
                self._emit("failed", self._stt_error)
        self.recorder = Recorder(on_level=self._on_audio_level)
        if config.WINDOWS:  # no keyboard on the Pi
            self._start_hotkey()
        if config.WAKE_WORD and self.mic_ok:
            try:
                from voice_orb.audio.wakeword import WakeWord
                self._wake = WakeWord(on_wake=lambda: self.request("wake"))
            except Exception as e:  # e.g. the model isn't downloaded: tap-to-talk still works
                traceback.print_exc()
                self._emit("failed", f"Wake word is off: {e}")

        self._emit("state", "idle")
        self._arm_wake()
        if self.brain and self.mic_ok:
            ways = [f"hold {config.PTT_KEY.upper()}"] if config.WINDOWS else []
            if self._wake:
                ways.append(f"say \"{config.WAKE_WORD.replace('_', ' ')}\"")
            ways.append("tap me" if config.KIOSK else "click me")
            how = ", or ".join(ways)
            self._emit("notice", f"Ready! {how[0].upper() + how[1:]} to talk.")

    def _arm_wake(self):
        """Listen for the wake word only while idle and not muted (so it never hears itself)."""
        if self._wake:
            if self.muted or self._recording:
                self._wake.stop()
            else:
                self._wake.start()

    def _start_hotkey(self):
        from pynput import keyboard
        try:
            key = keyboard.Key[config.PTT_KEY]
        except KeyError:
            print(f"Unknown PTT_KEY '{config.PTT_KEY}', using F9")
            key = keyboard.Key.f9

        def on_press(k):
            if k == key and not self._ptt_held:  # ignore key auto-repeat
                self._ptt_held = True
                self.request("start")

        def on_release(k):
            if k == key:
                self._ptt_held = False
                self.request("stop")

        self._listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self._listener.start()

    def _on_audio_level(self, rms):
        """Called by sounddevice's thread ~100 times a second while recording."""
        level = min(1.0, rms * 12 * config.MIC_GAIN)  # rough scaling so normal speech is ~0.3-0.8
        now = time.monotonic()
        # Adapt to the room: "talking" means clearly above the background noise (a fan or
        # traffic would otherwise count as talking forever, and it would never stop recording).
        self._smooth = level if self._smooth is None else self._smooth + (level - self._smooth) * 0.3
        self._floor = min(self._floor, self._smooth)
        if level > max(config.SPEECH_LEVEL, self._floor * 3):
            self._heard_sound = True
            self._last_loud = now
        if now - self._last_level_emit > 0.03:  # don't flood the UI
            self._last_level_emit = now
            self._emit("level", level)

    def _loop(self):
        while True:
            # Sleep until a command arrives. Only click-to-talk recording needs a
            # regular wake-up (to notice silence); otherwise this thread uses no CPU.
            wait = 0.1 if self._recording and self._click_mode else None
            try:
                command = self._commands.get(timeout=wait)
            except queue.Empty:
                self._check_auto_stop()
                continue

            if command == "quit":
                return
            elif command == "start":
                self._start_listening(click_mode=False)
            elif command == "stop":
                if self._recording:
                    self._finish_listening()
            elif command == "click":
                if self._recording:
                    self._finish_listening()
                else:
                    self._start_listening(click_mode=True)
            elif command == "wake":  # heard the wake word: listen like a tap, stop on silence
                self._start_listening(click_mode=True)
            elif command == "cancel":
                if self._recording:
                    self.recorder.stop()
                    self._recording = False
                    self._emit("state", "idle")
                self._arm_wake()
            elif command == "rearm":
                self._arm_wake()

    def _start_listening(self, click_mode):
        if self._recording:
            return
        if self.muted:
            self._emit("notice", "Mic is muted (right-click me to unmute).")
            return
        if not self.mic_ok:
            self._emit("failed", "No microphone found.")
            return
        if self.transcriber is None:
            self._emit("failed", self._stt_error or "Speech recognition isn't available.")
            return
        if self._wake:
            self._wake.stop()  # one mic stream at a time
        try:
            self.recorder.start()
        except self._MicError as e:
            self._emit("failed", str(e))
            self._arm_wake()
            return
        self._recording = True
        self._click_mode = click_mode
        self._heard_sound = False
        self._smooth, self._floor = None, 1.0
        self._rec_start = self._last_loud = time.monotonic()
        self._emit("state", "listening")

    def _check_auto_stop(self):
        """Click-to-talk: stop when you've gone quiet (push-to-talk stops on key release)."""
        if not (self._recording and self._click_mode):
            return
        now = time.monotonic()
        if self._heard_sound and now - self._last_loud > config.SILENCE_SECONDS:
            why = f"you went quiet {now - self._last_loud:.1f}s ago"
        elif not self._heard_sound and now - self._rec_start > config.NO_SPEECH_TIMEOUT:
            why = "no speech heard (raise MIC_GAIN?)"
        elif now - self._rec_start > config.MAX_RECORD_SECONDS:
            why = "hit the length limit: background noise kept it recording (raise SPEECH_LEVEL?)"
        else:
            return
        print(f"[timing] recording: {now - self._rec_start:.2f}s, stopped because {why} "
              f"(noise floor {self._floor:.3f}, talking above {max(config.SPEECH_LEVEL, self._floor * 3):.3f})",
              flush=True)
        self._finish_listening()

    def _finish_listening(self):
        audio = self.recorder.stop()
        self._recording = False
        self._emit("level", 0.0)
        self._handle(audio)
        # Ignore clicks/keys that piled up while we were busy (but keep "quit").
        quit_requested = False
        while True:
            try:
                if self._commands.get_nowait() == "quit":
                    quit_requested = True
            except queue.Empty:
                break
        if quit_requested:
            self.request("quit")
        self._arm_wake()

    def _on_speech_start(self):
        """The first audio of a reply is playing: log how long the whole command took to answer."""
        if self._answer_start is not None:
            timing.log("from end of speech to first audio", self._answer_start)
            self._answer_start = None

    def _handle(self, audio):
        """Speech -> text -> Claude -> speech. Never raises."""
        self._emit("state", "thinking")
        self._answer_start = timing.now()
        try:
            text = self.transcriber.transcribe(audio)
            if not text:
                self._emit("notice", "Didn't catch that.")
                return
            print("You:", text)
            self._emit("heard", text)

            if self.brain is None:
                self._emit("failed", f"No API key. Add it to {config.ENV_FILE} and restart.")
                return
            spoken = []

            def on_sentence(sentence):  # speak each sentence as soon as Claude has written it
                if not spoken:
                    self._emit("state", "speaking")
                spoken.append(sentence)
                self._speech.say(sentence)

            reply = self.brain.ask(text, on_sentence=on_sentence)
            print("Assistant:", reply)
            if self.brain.last_failed:
                self._emit("failed", "")  # just flash red; the reply explains
            self._emit("replied", reply)
            if not spoken:  # an error message (not streamed): say it now
                self._emit("state", "speaking")
                self._speech.say(reply)
            self._speech.wait()  # until the whole reply has been spoken
        except Exception as e:
            traceback.print_exc()
            self._emit("failed", f"Something went wrong: {e}")
        finally:
            self._emit("state", "idle")
