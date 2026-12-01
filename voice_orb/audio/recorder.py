"""
Microphone recording.

Records audio from the default microphone into a numpy array.
Whisper wants 16 kHz, mono, float32 audio, so that's what we record.

Test it on its own:
    python -m voice_orb.audio.recorder
It records 3 seconds, saves test_recording.wav, and plays it back.
"""

import threading
import wave

import numpy as np
import sounddevice as sd

from voice_orb import config
from voice_orb.config import SAMPLE_RATE

CHANNELS = 1  # mono


class MicError(Exception):
    """Raised when no usable microphone is found."""


def check_microphone():
    """Raise MicError with a friendly message if there's no input device."""
    try:
        device = sd.query_devices(kind="input")  # the default input device
    except Exception as e:
        where = ("check Windows Settings > Privacy & security > Microphone" if config.WINDOWS
                 else "check it shows up in: arecord -l")
        raise MicError(f"No microphone found. Plug one in or {where}.") from e
    return device["name"]


class Recorder:
    """
    Start/stop recorder for push-to-talk.

    Like a Java class with start() and stop() methods. While recording,
    sounddevice calls _callback() on a background thread with small chunks
    of audio, and we collect them in a list.
    """

    def __init__(self, on_level=None):
        """on_level: optional function called with the mic volume (RMS) of each chunk."""
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()  # like Java's synchronized
        self._on_level = on_level

    def _callback(self, indata, frames, time_info, status):
        # indata is a numpy array of shape (frames, channels). Copy it,
        # because sounddevice reuses the buffer.
        with self._lock:
            self._chunks.append(indata.copy())
        if self._on_level:
            # RMS = "average loudness" of this chunk (0 = silence)
            self._on_level(float(np.sqrt(np.mean(indata ** 2))))

    def start(self):
        if self._stream is not None:
            return  # already recording
        self._chunks = []
        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="float32",
                callback=self._callback,
            )
            self._stream.start()
        except Exception as e:
            self._stream = None
            raise MicError(f"Could not open the microphone: {e}") from e

    def stop(self):
        """Stop recording and return the audio as a 1-D float32 numpy array."""
        if self._stream is None:
            return np.zeros(0, dtype=np.float32)
        self._stream.stop()
        self._stream.close()
        self._stream = None
        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32)
            audio = np.concatenate(self._chunks, axis=0)
        return audio.flatten()  # (N, 1) -> (N,)


def record_seconds(seconds):
    """Simple fixed-length recording (used for testing)."""
    audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                   channels=CHANNELS, dtype="float32")
    sd.wait()  # block until recording is finished
    return audio.flatten()


def save_wav(path, audio):
    """Save float32 audio as a 16-bit WAV file (standard library only)."""
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(path, "wb") as f:
        f.setnchannels(CHANNELS)
        f.setsampwidth(2)  # 2 bytes = 16 bits
        f.setframerate(SAMPLE_RATE)
        f.writeframes(pcm.tobytes())


# This block only runs when you run this file directly (like Java's main).
if __name__ == "__main__":
    try:
        print("Using microphone:", check_microphone())
        print("Recording for 3 seconds... say something!")
        audio = record_seconds(3)
        print(f"Got {len(audio)} samples. Peak volume: {np.abs(audio).max():.3f}")
        if np.abs(audio).max() < 0.01:
            print("That was very quiet - is the right mic selected / unmuted?")
        save_wav("test_recording.wav", audio)
        print("Saved test_recording.wav. Playing it back...")
        sd.play(audio, SAMPLE_RATE)
        sd.wait()
        print("Done.")
    except MicError as e:
        print("Error:", e)
