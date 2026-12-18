# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import time

from kivy.app import App

from application.services.recorder_service import IRecorderController

logger = logging.getLogger(__name__)

try:
    import numpy as np
    import sounddevice as sd
    import soundfile as sf
    HAS_DESKTOP_AUDIO = True

    # Check if PortAudio is actually available (not just imported)
    try:
        sd.query_devices()
    except (OSError, RuntimeError) as e:
        logger.warning(f"PortAudio library not found: {e}")
        HAS_DESKTOP_AUDIO = False
except (ImportError, OSError) as e:
    # ImportError: library not installed
    # OSError: library installed but PortAudio not found
    logger.warning(f"Desktop audio libraries not available: {e}")
    HAS_DESKTOP_AUDIO = False
    sd = None
    sf = None
    np = None


class RecorderControllerDesktop(IRecorderController):
    """
    Desktop implementation of IRecorderController.
    Uses sounddevice and soundfile for audio recording.
    """

    def __init__(self):
        self.recording = False
        self.audio_data = None

    def _set_status(self, status_label, message: str):
        if hasattr(status_label, 'text'):
            status_label.text = message
        else:
            logger.info(message)

    def get_initial_status(self, status_label):
        if not HAS_DESKTOP_AUDIO:
            self._set_status(status_label, "[!] Desktop audio recording libraries are not available")
            return False
        return True

    def start_recording(self, status_label):
        if not HAS_DESKTOP_AUDIO:
            self._set_status(status_label, "[!] Audio recording not available - PortAudio library required")
            return None

        self.recording = True
        app = App.get_running_app()
        fs = 44100
        recorded_file_wav = os.path.join(app.get_home_dir(), f'tmp_{int(time.time())}.wav')
        max_duration = 15  # seconds
        buffer = []

        try:
            with sd.InputStream(samplerate=fs, channels=1, dtype='int16') as stream:
                for _ in range(int(fs * max_duration / 1024)):
                    if not self.recording:
                        break
                    data, __ = stream.read(1024)
                    buffer.append(data)
        except (OSError, RuntimeError, sd.PortAudioError) as e:
            self._set_status(status_label, f"[!] Recording error: {e}")
            return None

        if not buffer:
            return None

        self.audio_data = np.concatenate(buffer, axis=0)
        for _ in range(5):
            try:
                if os.path.exists(recorded_file_wav):
                    os.remove(recorded_file_wav)
                break
            except PermissionError:
                time.sleep(0.2)

        try:
            # WAVEX stores the channel layout: ffpyplayer cannot play a plain WAV header
            # ("Channel layout change is not supported")
            sf.write(recorded_file_wav, self.audio_data, fs, format='WAVEX')
        except (OSError, RuntimeError) as e:
            self._set_status(status_label, f"[!] Recording error: {e}")
            return None
        return recorded_file_wav

    def stop_recording(self, status_label):
        self.recording = False
