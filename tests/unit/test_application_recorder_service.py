# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for RecorderService."""

from unittest.mock import Mock

import pytest

from application.services.recorder_service import (
    RecorderService,
    cleanup_temporary_recordings,
    is_temporary_recording,
    remove_temporary_recording,
)


class TestRecorderService:
    """Test recorder service."""

    @pytest.fixture
    def mock_controller(self):
        """Create a mock recorder controller."""
        controller = Mock()
        controller.get_initial_status.return_value = "Ready"
        controller.start_recording.return_value = "Recording..."
        controller.stop_recording.return_value = "/path/to/recording.mp3"
        return controller

    @pytest.fixture
    def recorder_service(self, mock_controller):
        """Create a recorder service instance for testing."""
        return RecorderService(mock_controller)

    def test_get_initial_status(self, recorder_service, mock_controller):
        """Test getting initial status."""
        result = recorder_service.get_initial_status()

        assert result == "Ready"
        mock_controller.get_initial_status.assert_called_once()

    def test_start_recording(self, recorder_service, mock_controller):
        """Test starting recording."""
        result = recorder_service.start_recording()

        assert result == "Recording..."
        assert recorder_service.is_recording() is True
        mock_controller.start_recording.assert_called_once()

    def test_stop_recording(self, recorder_service, mock_controller):
        """Test stopping recording."""
        recorder_service.start_recording()
        result = recorder_service.stop_recording()

        assert result == "/path/to/recording.mp3"
        assert recorder_service.is_recording() is False
        mock_controller.stop_recording.assert_called_once()

class TestCleanupTemporaryRecordings:
    def test_removes_generated_recordings_for_all_platforms(self, tmp_path):
        filenames = (
            'tmp_123.wav',
            'tmp_123.mp3',
            'tmp_123.3gp',
            'tmp_123.m4a',
            'tmp_123_chunk1.wav',
            'tmp_123_chunk12.wav',
        )
        for filename in filenames:
            (tmp_path / filename).write_bytes(b'audio')

        removed_count = cleanup_temporary_recordings(str(tmp_path))

        assert removed_count == len(filenames)
        assert not any((tmp_path / filename).exists() for filename in filenames)

    def test_preserves_unrelated_files(self, tmp_path):
        filenames = ('word.mp3', 'tmp_recording.mp3', 'tmp_123.txt', 'word_chunk1.wav', 'tmp_123_chunk1.mp3')
        for filename in filenames:
            (tmp_path / filename).write_bytes(b'data')

        removed_count = cleanup_temporary_recordings(str(tmp_path))

        assert removed_count == 0
        assert all((tmp_path / filename).exists() for filename in filenames)



class TestRemoveTemporaryRecording:
    def test_removes_recording(self, tmp_path):
        recording = tmp_path / 'tmp_1797621250.wav'
        recording.write_bytes(b'audio')

        assert remove_temporary_recording(str(recording)) is True
        assert not recording.exists()

    def test_keeps_reference_sound(self, tmp_path):
        reference = tmp_path / 'hello.mp3'
        reference.write_bytes(b'audio')

        assert remove_temporary_recording(str(reference)) is False
        assert reference.exists()

    @pytest.mark.parametrize('path', [None, ''])
    def test_ignores_empty_path(self, path):
        assert remove_temporary_recording(path) is False

    def test_missing_file(self, tmp_path):
        assert remove_temporary_recording(str(tmp_path / 'tmp_1.wav')) is False

    def test_is_temporary_recording(self):
        assert is_temporary_recording('/home/user/.tlum/tmp_1797621250.3gp')
        assert not is_temporary_recording('/home/user/.tlum/tmp_1797621250.3gp/hello.mp3')
        assert not is_temporary_recording(None)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
