# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import os
import re
from abc import ABC, abstractmethod

# Recordings of the Speaking game (`tmp_<timestamp>.<ext>`) and per-second chunks left by former versions
_TEMPORARY_RECORDING_PATTERN = re.compile(r'tmp_\d+(?:\.(?:wav|mp3|3gp|m4a)|_chunk\d+\.wav)\Z')


def is_temporary_recording(path: str | None) -> bool:
    """Whether the path names a recording file created by the Speaking game."""
    return bool(path) and _TEMPORARY_RECORDING_PATTERN.fullmatch(os.path.basename(path)) is not None


def remove_temporary_recording(path: str | None) -> bool:
    """
    Remove a single recording of the Speaking game; any other file (e.g. a reference sound) is kept.
    Returns True when the file was removed. A file that is still locked (e.g. by a player on Windows)
    is kept and removed by `cleanup_temporary_recordings` on the next stop / start of the application.
    """
    if not is_temporary_recording(path):
        return False
    try:
        os.remove(path)
    except OSError:
        return False
    return True


def cleanup_temporary_recordings(home_dir: str) -> int:
    """Remove stale recording files created by the Speaking game."""
    removed_count = 0
    try:
        entries = os.scandir(home_dir)
    except OSError:
        return removed_count

    with entries:
        for entry in entries:
            if not _TEMPORARY_RECORDING_PATTERN.fullmatch(entry.name):
                continue
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                os.remove(entry.path)
            except OSError:
                continue
            removed_count += 1

    return removed_count


class IRecorderController(ABC):
    """Interface for audio recording controllers."""

    @abstractmethod
    def get_initial_status(self, status_label: str) -> str:
        """Get the initial recording status message."""
        pass

    @abstractmethod
    def start_recording(self, status_label: str) -> str:
        """Start recording and return status message."""
        pass

    @abstractmethod
    def stop_recording(self, status_label: str) -> str:
        """Stop recording and return status message with file path."""
        pass


class RecorderService:
    """
    Application service for audio recording.
    Single Responsibility: Coordinate audio recording operations.
    """

    def __init__(self, recorder_controller: IRecorderController):
        self._recorder = recorder_controller
        self._is_recording = False

    def get_initial_status(self, status_label: str = "Ready to record") -> str:
        """Get the initial status message."""
        return self._recorder.get_initial_status(status_label)

    def start_recording(self, status_label: str = "Recording...") -> str:
        """
        Start recording audio.

        Returns:
            Status message
        """
        self._is_recording = True
        return self._recorder.start_recording(status_label)

    def stop_recording(self, status_label: str = "Processing...") -> str:
        """
        Stop recording audio.

        Returns:
            Status message with file path
        """
        self._is_recording = False
        return self._recorder.stop_recording(status_label)

    def is_recording(self) -> bool:
        """Check if currently recording."""
        return self._is_recording
