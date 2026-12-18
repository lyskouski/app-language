# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import re
from typing import Any

from domain.services.audio_comparator import IAudioComparator

logger = logging.getLogger(__name__)


try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False
    np = None

try:
    import librosa
    HAS_LIBROSA = True
except ImportError:
    HAS_LIBROSA = False
    librosa = None

# Analysis sample rate: audio is decoded (through libsndfile, no ffmpeg binary needed), down-mixed and resampled once
SAMPLE_RATE = 16000
HOP_LENGTH = 512


class LibrosaAudioComparator(IAudioComparator):
    """
    Audio comparator implementation using librosa for feature extraction.
    Infrastructure implementation of the domain interface.
    """

    # Silence detection (in milliseconds / dB below the average loudness of the clip)
    MIN_SILENCE_MS = 140
    SEEK_STEP_MS = 5
    SILENCE_OFFSET_DB = 20.0
    SILENCE_FALLBACK_DB = -45.0
    CHUNK_MS = 1000

    def is_available(self) -> bool:
        """Check if all required dependencies are available."""
        return HAS_NUMPY and HAS_LIBROSA

    def compare_audio(
        self,
        original_path: str,
        recorded_path: str,
        reference_text: str = ""
    ) -> list[dict[str, Any]]:
        """Compare two audio files and return similarity analysis."""
        if not self.is_available():
            logger.warning("Audio comparison requires numpy and librosa")
            return [{"score": 75.0, "feedback": "Audio comparison not available"}]

        logger.debug(f"Comparing audio files: {original_path} vs {recorded_path}")

        try:
            original = self._load_audio(original_path)
            recorded = self._load_audio(recorded_path)
            words = self._tokenize_words(reference_text)
            if words:
                return self._compare_by_words(original, recorded, words)
            return self._compare_by_seconds(original, recorded)
        except Exception as e:
            logger.error(f"Failed comparing audio: {e}")
            return [{"score": 0.0, "feedback": f"Error: {str(e)}"}]

    def _load_audio(self, audio_path: str) -> Any:
        """Decode a file into mono float samples at SAMPLE_RATE."""
        samples, _ = librosa.load(audio_path, sr=SAMPLE_RATE, mono=True)
        return samples

    def _compare_by_words(self, original: Any, recorded: Any, words: list[str]) -> list[dict[str, Any]]:
        """Compare two clips using word-level timing from reference audio and DTW mapping."""
        features_original = self._extract_feature_sequence(original)
        features_recorded = self._extract_feature_sequence(recorded)

        # DTW path maps reference frames to recorded frames (forced-alignment style).
        _, path = librosa.sequence.dtw(X=features_original, Y=features_recorded, metric='euclidean')
        path = np.asarray(path)[::-1]

        reference_segments = self._word_boundaries_from_audio(original, len(words))
        if not reference_segments:
            return self._compare_by_seconds(original, recorded)

        summary = []
        for idx, (start_ms, end_ms) in enumerate(reference_segments):
            ref_start = int(librosa.time_to_frames(start_ms / 1000.0, sr=SAMPLE_RATE, hop_length=HOP_LENGTH))
            ref_end = int(librosa.time_to_frames(end_ms / 1000.0, sr=SAMPLE_RATE, hop_length=HOP_LENGTH))
            ref_end = max(ref_end, ref_start + 1)

            rec_start, rec_end = self._mapped_recorded_frame_range(path, ref_start, ref_end)
            ref_vector = self._segment_vector(features_original, ref_start, ref_end)
            rec_vector = self._segment_vector(features_recorded, rec_start, rec_end)

            deviation = float(np.linalg.norm(ref_vector - rec_vector))
            score = self._deviation_to_score(deviation)
            word_value = words[idx] if idx < len(words) else f"w{idx + 1}"
            summary.append({
                "word_index": idx + 1,
                "word": word_value,
                "second": idx + 1,
                "deviation": deviation,
                "score": score,
                "feedback": self._feedback_for_score(score)
            })

        return summary

    def _compare_by_seconds(self, original: Any, recorded: Any) -> list[dict[str, Any]]:
        """Fallback comparison split into 1-second chunks."""
        parts_original = self._chunk_audio(original)
        parts_recorded = self._chunk_audio(recorded)

        summary = []
        for i, part in enumerate(parts_original):
            deviation = 100.0
            if i < len(parts_recorded):
                deviation = self._compare_features(part, parts_recorded[i])
            score = self._deviation_to_score(deviation)
            summary.append({
                "second": i + 1,
                "deviation": float(deviation),
                "score": score,
                "feedback": self._feedback_for_score(score)
            })
        return summary

    def _tokenize_words(self, reference_text: str) -> list[str]:
        """Extract words from expected sentence for word-level scoring."""
        if not reference_text:
            return []
        return re.findall(r"[\w']+", reference_text, flags=re.UNICODE)

    def _word_boundaries_from_audio(self, samples: Any, word_count: int) -> list[tuple]:
        """Estimate word boundaries (ms) from silence gaps and normalize to expected word count."""
        if word_count <= 0:
            return []

        total_ms = max(self._duration_ms(samples), 1)
        segments = [(start, end) for start, end in self._detect_nonsilent(samples) if end > start]
        if not segments:
            return self._uniform_segments(total_ms, word_count)

        return self._fit_segments_to_count(segments, word_count, total_ms)

    def _duration_ms(self, samples: Any) -> int:
        return int(len(samples) * 1000 // SAMPLE_RATE)

    def _detect_nonsilent(self, samples: Any) -> list[tuple]:
        """
        Speech ranges (ms) between silences: a silence is a window of MIN_SILENCE_MS (moved by SEEK_STEP_MS)
        which RMS stays SILENCE_OFFSET_DB below the RMS of the whole clip.
        """
        total_ms = self._duration_ms(samples)
        window_ms = self.MIN_SILENCE_MS
        step_ms = self.SEEK_STEP_MS
        if total_ms < window_ms:
            return [(0, total_ms)] if total_ms > 0 else []

        samples_per_ms = SAMPLE_RATE // 1000
        squares = np.square(samples[:total_ms * samples_per_ms].astype(np.float64))
        overall_rms = float(np.sqrt(np.mean(squares)))
        if overall_rms > 0:
            threshold_db = 20.0 * np.log10(overall_rms) - self.SILENCE_OFFSET_DB
        else:
            threshold_db = self.SILENCE_FALLBACK_DB
        threshold = 10.0 ** (threshold_db / 20.0)

        last_start = total_ms - window_ms
        starts = np.arange(0, last_start + 1, step_ms)
        if last_start % step_ms:
            starts = np.append(starts, last_start)

        # Windowed RMS for every candidate start through a cumulative sum of squared samples
        cumulative = np.concatenate(([0.0], np.cumsum(squares)))
        window = window_ms * samples_per_ms
        begin = starts * samples_per_ms
        window_rms = np.sqrt((cumulative[begin + window] - cumulative[begin]) / window)
        silence_starts = starts[window_rms <= threshold].tolist()
        if not silence_starts:
            return [(0, total_ms)]

        # Merge overlapping silent windows into ranges
        silent_ranges = []
        range_start = previous = silence_starts[0]
        for start in silence_starts[1:]:
            if start != previous + step_ms and start > previous + window_ms:
                silent_ranges.append((range_start, previous + window_ms))
                range_start = start
            previous = start
        silent_ranges.append((range_start, previous + window_ms))

        if silent_ranges[0] == (0, total_ms):
            return []

        nonsilent = []
        previous_end = 0
        for start, end in silent_ranges:
            nonsilent.append((previous_end, start))
            previous_end = end
        if previous_end != total_ms:
            nonsilent.append((previous_end, total_ms))
        if nonsilent[0] == (0, 0):
            nonsilent.pop(0)
        return [(int(start), int(end)) for start, end in nonsilent]

    def _fit_segments_to_count(self, segments: list[tuple], target_count: int, total_ms: int) -> list[tuple]:
        """Merge or split speech segments to match expected word count."""
        normalized = list(segments)

        while len(normalized) > target_count:
            min_idx = 0
            min_gap = float('inf')
            for idx in range(len(normalized) - 1):
                gap = normalized[idx + 1][0] - normalized[idx][1]
                if gap < min_gap:
                    min_gap = gap
                    min_idx = idx
            merged = (normalized[min_idx][0], normalized[min_idx + 1][1])
            normalized[min_idx:min_idx + 2] = [merged]

        while len(normalized) < target_count:
            longest_idx = max(range(len(normalized)), key=lambda i: normalized[i][1] - normalized[i][0])
            start, end = normalized[longest_idx]
            if end - start < 30:
                break
            mid = (start + end) // 2
            normalized[longest_idx:longest_idx + 1] = [(start, mid), (mid, end)]

        if len(normalized) != target_count:
            return self._uniform_segments(total_ms, target_count)
        return normalized

    def _uniform_segments(self, total_ms: int, count: int) -> list[tuple]:
        """Create equal-duration segments as a fallback boundary source."""
        segment_ms = max(total_ms // max(count, 1), 1)
        segments = []
        for idx in range(count):
            start = idx * segment_ms
            end = total_ms if idx == count - 1 else (idx + 1) * segment_ms
            segments.append((start, max(end, start + 1)))
        return segments

    def _extract_feature_sequence(self, samples: Any) -> Any:
        """Return MFCC feature sequence (frames of HOP_LENGTH samples)."""
        return librosa.feature.mfcc(y=samples, sr=SAMPLE_RATE, n_mfcc=13, hop_length=HOP_LENGTH)

    def _mapped_recorded_frame_range(self, path: Any, ref_start: int, ref_end: int) -> tuple:
        """Map a reference frame span to recorded frame span using DTW path."""
        ref_frames = path[:, 0]
        rec_frames = path[:, 1]
        mask = (ref_frames >= ref_start) & (ref_frames < ref_end)
        if np.any(mask):
            selected = rec_frames[mask]
            rec_start = int(np.min(selected))
            rec_end = int(np.max(selected)) + 1
            return rec_start, rec_end

        nearest_idx = int(np.argmin(np.abs(ref_frames - ref_start)))
        rec_anchor = int(rec_frames[nearest_idx])
        return rec_anchor, rec_anchor + 1

    def _segment_vector(self, features: Any, start_idx: int, end_idx: int) -> Any:
        """Compute mean MFCC vector for a frame interval."""
        max_frames = features.shape[1]
        start = max(0, min(start_idx, max_frames - 1))
        end = max(start + 1, min(end_idx, max_frames))
        return np.mean(features[:, start:end], axis=1)

    def _deviation_to_score(self, deviation: float) -> float:
        """Convert MFCC distance to a 0-100 score (higher is better)."""
        distance = max(float(deviation), 0.0)
        return max(0.0, min(100.0, 100.0 / (1.0 + (distance / 25.0))))

    def _feedback_for_score(self, score: float) -> str:
        """Build a simple quality label for a segment score."""
        if score >= 85.0:
            return "Excellent"
        if score >= 70.0:
            return "Good"
        if score >= 50.0:
            return "Needs improvement"
        return "Try again"

    def _chunk_audio(self, samples: Any) -> list[Any]:
        """Split audio into 1-second chunks."""
        chunk_length = SAMPLE_RATE * self.CHUNK_MS // 1000
        return [samples[start:start + chunk_length] for start in range(0, len(samples), chunk_length)]

    def _compare_features(self, chunk_original: Any, chunk_recorded: Any) -> float:
        """Compare features between two audio chunks."""
        features_original = self._extract_features(chunk_original)
        features_recorded = self._extract_features(chunk_recorded)
        return float(np.linalg.norm(features_original - features_recorded))

    def _extract_features(self, samples: Any) -> Any:
        """Extract mean MFCC features of an audio chunk."""
        mfccs = librosa.feature.mfcc(y=samples, sr=SAMPLE_RATE, n_mfcc=13)
        return np.mean(mfccs.T, axis=0)
