# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for RecorderControllerDesktop."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

import controller.recorder_controller_desktop as recorder_module

if not recorder_module.HAS_DESKTOP_AUDIO:
    pytest.skip('sounddevice / soundfile / PortAudio are not available', allow_module_level=True)

np = recorder_module.np
sf = recorder_module.sf


class _FakeInputStream:
    """Microphone stub: serves `chunks` blocks of a tone, then stops the recorder."""

    def __init__(self, recorder, chunks=10, **_kwargs):
        self._recorder = recorder
        self._left = chunks

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, frames):
        self._left -= 1
        if self._left <= 0:
            self._recorder.recording = False
        time = np.arange(frames) / 44100
        return (0.3 * np.sin(2 * np.pi * 440 * time) * 32767).astype('int16').reshape(-1, 1), False


@pytest.fixture
def recorder(tmp_path):
    controller = recorder_module.RecorderControllerDesktop()
    app = SimpleNamespace(get_home_dir=lambda: str(tmp_path))
    with patch.object(recorder_module.App, 'get_running_app', return_value=app), \
            patch.object(recorder_module.sd, 'InputStream', lambda **kw: _FakeInputStream(controller, **kw)):
        yield controller


def test_recording_saved_as_playable_wav(recorder, tmp_path):
    path = recorder.start_recording(None)

    assert path is not None and path.startswith(str(tmp_path)) and path.endswith('.wav')
    info = sf.info(path)
    # ffpyplayer fails on a plain WAV header ("Channel layout change is not supported")
    assert info.format == 'WAVEX'
    assert info.channels == 1 and info.samplerate == 44100
    assert info.frames == 10 * 1024


def test_recording_write_error_returns_none(recorder):
    with patch.object(recorder_module.sf, 'write', side_effect=RuntimeError('disk full')):
        assert recorder.start_recording(None) is None
