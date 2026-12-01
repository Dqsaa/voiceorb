"""
Wake word ("hey jarvis" by default) with openWakeWord, running on the CPU.

While the assistant is idle, a mic stream feeds 80 ms chunks to a small model.
When it hears the wake word it calls on_wake() and stops; the assistant
restarts it once it has answered (so it never hears its own voice).

Choose the word in .env: WAKE_WORD=hey_jarvis (built-in: hey_jarvis, alexa,
hey_mycroft, hey_rhasspy) or WAKE_WORD=/path/to/your_model.onnx.

Test it on its own (say the wake word):
    python -m voice_orb.audio.wakeword
"""

import numpy as np

from voice_orb import config

CHUNK = 1280  # 80 ms at 16 kHz: the size openWakeWord is built for


class WakeWord:
    def __init__(self, on_wake):
        from openwakeword.model import Model  # loaded only when the wake word is on

        self._on_wake = on_wake
        # onnx runs everywhere; vad_threshold makes it ignore sound that isn't a voice
        self.model = Model(wakeword_models=[config.WAKE_WORD], inference_framework="onnx",
                           vad_threshold=0.3)
        self._stream = None

    def start(self):
        if self._stream is not None:
            return
        import sounddevice as sd
        self.model.reset()  # forget the audio from last time
        self._fired = False
        self._stream = sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype="int16",
                                      blocksize=CHUNK, callback=self._callback)
        self._stream.start()

    def stop(self):
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def _callback(self, indata, frames, time_info, status):
        # A far-away voice is quiet: boost it (clipped) so the model hears it clearly.
        audio = np.clip(indata[:, 0].astype(np.int32) * config.MIC_GAIN, -32768, 32767).astype(np.int16)
        scores = self.model.predict(audio)
        if not self._fired and max(scores.values()) >= config.WAKE_THRESHOLD:
            self._fired = True  # the score stays high for a few chunks: report it once
            self._on_wake()


if __name__ == "__main__":
    import time
    heard = []
    w = WakeWord(lambda: heard.append(time.strftime("%H:%M:%S")))
    w.start()
    print(f"Listening for '{config.WAKE_WORD}' (Ctrl+C to stop)...")
    try:
        while True:
            time.sleep(0.5)
            while heard:
                print("Heard the wake word at", heard.pop(0))
    except KeyboardInterrupt:
        w.stop()
