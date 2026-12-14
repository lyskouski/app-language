# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import threading
import time

from android.permissions import Permission, check_permission, request_permissions
from jnius import autoclass
from kivy.app import App

from android import activity
from application.services.recorder_service import IRecorderController

logger = logging.getLogger(__name__)


class RecorderControllerAndroid(IRecorderController):
    """
    Android implementation of IRecorderController.
    Uses Android MediaRecorder API for audio recording.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.media_recorder = None
        self.is_available = False
        try:
            self.MediaRecorder = autoclass('android.media.MediaRecorder')
            self.AudioSource = autoclass('android.media.MediaRecorder$AudioSource')
            self.OutputFormat = autoclass('android.media.MediaRecorder$OutputFormat')
            self.AudioEncoder = autoclass('android.media.MediaRecorder$AudioEncoder')
            activity.bind(on_activity_result=self._on_permission_result)
            self.is_available = True
        except ImportError as e:
            logger.warning(f"Android audio not available: {e}")
            self.is_available = False

    def _on_permission_result(self, request_code = 200, permissions = None, grant_results = None):
        try:
            if check_permission(Permission.RECORD_AUDIO):
                self.is_available = True
            else:
                self.is_available = False
                # Request permission, but don't loop requests from callbacks.
                request_permissions([Permission.RECORD_AUDIO])
        except Exception as e:
            logger.error(f"Failed handling permission result: {e}")

    def _set_status(self, status_label, message: str):
        if hasattr(status_label, 'text'):
            status_label.text = message
        else:
            logger.info(message)

    def get_initial_status(self, status_label):
        self._on_permission_result()
        if self.is_available:
            self._set_status(status_label, "Audio recording is ready")
        else:
            self._set_status(status_label, "[!] Audio recording is not available")
        return self.is_available

    def start_recording(self, status_label):
        if not self.is_available:
            self._set_status(status_label, "[!] Audio recording is not available")
            return None
        app = App.get_running_app()
        recorded_file = app.get_with_home_dir(f'tmp_{int(time.time())}.3gp')
        with self._lock:
            if self.media_recorder is not None:
                self._set_status(status_label, "[!] Recording is already in progress")
                return None
            try:
                recorder = self.MediaRecorder()
                recorder.setAudioSource(self.AudioSource.MIC)
                recorder.setOutputFormat(self.OutputFormat.THREE_GPP)
                recorder.setAudioEncoder(self.AudioEncoder.AMR_NB)
                recorder.setOutputFile(recorded_file)
                recorder.prepare()
                recorder.start()
                self.media_recorder = recorder
            except Exception as e:
                self.media_recorder = None
                self._set_status(status_label, f"[!] Recording failed: {e}")
                return None
        return recorded_file

    def stop_recording(self, status_label):
        with self._lock:
            recorder = self.media_recorder
            self.media_recorder = None

        if recorder is None:
            self._set_status(status_label, "[!] No active recording to stop")
            return False

        try:
            recorder.stop()
            recorder.release()
            return True
        except Exception as e:
            try:
                recorder.release()
            except Exception:
                pass
            self._set_status(status_label, f"[!] Error stopping Android recording: {e}")
            return False
