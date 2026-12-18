# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for the cleanup of recordings in RecorderWidget."""

from types import SimpleNamespace
from unittest.mock import Mock

from component.recorder_widget import RecorderWidget


def _widget(last_recorded_path=None, play_path=None):
    """Only the state used by `_discard_last_recording` (no Kivy window is needed)."""
    return SimpleNamespace(
        _last_recorded_path=last_recorded_path,
        play_button=SimpleNamespace(file_path=play_path),
        _media_service=Mock(),
    )


def test_discard_removes_previous_recording(tmp_path):
    recording = tmp_path / 'tmp_1797621250.wav'
    recording.write_bytes(b'audio')
    widget = _widget(str(recording), str(recording))

    RecorderWidget._discard_last_recording(widget)

    assert not recording.exists()
    assert widget._last_recorded_path is None
    assert widget.play_button.file_path is None
    widget._media_service.stop_audio.assert_called_once()


def test_discard_keeps_reference_sound(tmp_path):
    reference = tmp_path / 'hello.mp3'
    reference.write_bytes(b'audio')
    widget = _widget(play_path=str(reference))

    RecorderWidget._discard_last_recording(widget)

    assert reference.exists()


def test_discard_without_recording_does_not_stop_playback():
    widget = _widget()

    RecorderWidget._discard_last_recording(widget)

    widget._media_service.stop_audio.assert_not_called()
