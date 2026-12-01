"""
Text-to-speech, loaded once and reused.

- Windows: the built-in SAPI voice. It reports each word as it starts (on_word).
- Linux (the Pi): Piper, a local neural voice. We play its audio ourselves, so we
  report the real loudness of what's playing (on_level) and the orb follows it.

SpeechQueue speaks sentences on its own thread, so the first sentence of a reply
can play while Claude is still writing the rest.

Test it on its own:
    python -m voice_orb.audio.speaker "Hello, I am your assistant"
    python -m voice_orb.audio.speaker --voices        (list installed voices)
"""

import math
import queue
import re
import sys
import threading

import numpy as np

from voice_orb import config, timing

_voice = None  # one voice for the whole run (on Windows, use it from the thread that created it)
BLOCK = 1024   # Piper playback block: ~46 ms at 22 kHz, one loudness update per block


def get_voice():
    """The speech voice, created the first time and reused after that."""
    global _voice
    if _voice is None:
        if config.WINDOWS:
            import comtypes.client
            _voice = comtypes.client.CreateObject("SAPI.SpVoice")
            voices = _voice.GetVoices()
            if config.TTS_VOICE_INDEX < voices.Count:
                _voice.Voice = voices.Item(config.TTS_VOICE_INDEX)
            # words per minute -> SAPI's -10..10 scale (each step is ~10% faster, 0 = ~200 wpm)
            _voice.Rate = max(-10, min(10, round(math.log(config.TTS_RATE / 200, 1.1))))
        else:
            from piper import PiperVoice
            _voice = PiperVoice.load(config.PIPER_VOICE)
    return _voice


def voice_names():
    if not config.WINDOWS:
        return [f"Piper: {config.PIPER_VOICE.rsplit('/', 1)[-1]}"] if get_voice() else []
    voices = get_voice().GetVoices()
    return [voices.Item(i).GetDescription() for i in range(voices.Count)]


def _clean(text):
    """Strip markdown symbols so the voice doesn't read out '*' or '#'."""
    return re.sub(r"[*_#`>]", "", text).strip()


def speak(text, on_word=None, on_level=None, on_start=None):
    """
    Say the text out loud. Blocks until finished.
    on_word:  called each time a word starts (Windows voice).
    on_level: called with the loudness 0..1 of the audio as it plays (Piper).
    on_start: called once, right when the audio starts playing.
    """
    text = _clean(text)
    if not text:
        return
    try:
        if config.WINDOWS:
            _speak_sapi(text, on_word, on_start)
        else:
            _speak_piper(text, on_level, on_start)
    except Exception as e:
        # Speech failing should never crash the assistant.
        print(f"(Text-to-speech error: {e})")


def _speak_sapi(text, on_word, on_start):
    voice = get_voice()
    voice.Speak(text, 1)  # 1 = asynchronous, so we can watch which word it's on
    if on_start:
        on_start()
    last = -1
    while not voice.WaitUntilDone(40):  # sleeps up to 40 ms at a time while speaking (no busy loop)
        word = voice.Status.InputWordPosition
        if word != last:
            last = word
            if on_word:
                on_word()


def _speak_piper(text, on_level, on_start):
    import sounddevice as sd

    voice = get_voice()
    stream = None
    start = timing.now()
    try:
        # Piper yields one chunk per sentence, so speech starts before the whole text is made.
        for chunk in voice.synthesize(text):
            audio = chunk.audio_int16_array
            timing.log("piper synthesis", start, f"({len(audio) / chunk.sample_rate:.1f}s of speech)")
            if stream is None:
                stream = sd.OutputStream(samplerate=chunk.sample_rate, channels=1, dtype="int16")
                stream.start()
                if on_start:
                    on_start()
            for i in range(0, len(audio), BLOCK):
                block = audio[i:i + BLOCK]
                if on_level:
                    rms = float(np.sqrt(np.mean((block.astype(np.float32) / 32768) ** 2)))
                    on_level(min(1.0, rms * 5))  # normal speech -> ~0.3-0.8
                stream.write(block)  # waits while the output buffer is full: paced by playback
            start = timing.now()
    finally:
        if stream is not None:
            stream.stop()  # lets the last block finish playing
            stream.close()
        if on_level:
            on_level(0.0)


class SpeechQueue:
    """
    Speaks sentences one after another on its own thread (which also owns the voice:
    on Windows the voice must be used from the thread that created it).
    say() returns at once; wait() blocks until everything queued has been spoken.
    """

    def __init__(self, on_word=None, on_level=None, on_start=None):
        self._callbacks = dict(on_word=on_word, on_level=on_level, on_start=on_start)
        self._queue = queue.Queue()
        self._ready = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="speech").start()
        self._ready.wait()  # the voice is loaded before the first say()

    def _run(self):
        if config.WINDOWS:
            import comtypes
            comtypes.CoInitialize()  # SAPI is a COM object
        try:
            get_voice()
        finally:
            self._ready.set()
        while True:
            text = self._queue.get()  # sleeps until there's something to say
            if text is not None:
                speak(text, **self._callbacks)
            self._queue.task_done()

    def say(self, text):
        self._queue.put(text)

    def wait(self):
        self._queue.join()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--voices":
        for i, name in enumerate(voice_names()):
            print(f"{i}: {name}")
    else:
        message = " ".join(sys.argv[1:]) or "Hello! Text to speech is working."
        print("Speaking:", message)
        speak(message)
