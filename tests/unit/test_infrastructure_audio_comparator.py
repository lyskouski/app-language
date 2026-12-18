# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for LibrosaAudioComparator."""

from unittest.mock import patch

import pytest

from domain.services.audio_comparator import IAudioComparator
from infrastructure.audio.librosa_audio_comparator import (
    SAMPLE_RATE,
    LibrosaAudioComparator,
)

np = pytest.importorskip('numpy')


def _bursts(spans_ms, total_ms=3000, frequency=440.0):
    """Tones (with smooth edges) at the given ms ranges, silence in between."""
    samples = np.zeros(total_ms * SAMPLE_RATE // 1000, dtype=np.float32)
    for start_ms, end_ms in spans_ms:
        start, end = start_ms * SAMPLE_RATE // 1000, end_ms * SAMPLE_RATE // 1000
        time = np.arange(end - start) / SAMPLE_RATE
        samples[start:end] = 0.5 * np.sin(2 * np.pi * frequency * time) * np.hanning(end - start)
    return samples


class TestLibrosaAudioComparator:
    """Test audio comparator implementation."""

    @pytest.fixture
    def comparator(self):
        """Create a comparator instance for testing."""
        return LibrosaAudioComparator()

    def test_implements_interface(self, comparator):
        """Test that comparator implements IAudioComparator."""
        assert isinstance(comparator, IAudioComparator)

    def test_is_available(self, comparator):
        """Test availability check."""
        # Should return bool based on dependencies
        result = comparator.is_available()
        assert isinstance(result, bool)

    def test_compare_audio_without_dependencies(self, comparator):
        """Test audio comparison when dependencies are unavailable."""
        with patch('infrastructure.audio.librosa_audio_comparator.HAS_NUMPY', False):
            comparator_no_deps = comparator
            result = comparator_no_deps.compare_audio("fake1.mp3", "fake2.mp3")

            assert isinstance(result, list)
            assert len(result) > 0
            assert "feedback" in result[0]



class TestLibrosaAudioComparatorSignal:
    """Signal processing without pydub / ffmpeg."""

    @pytest.fixture
    def comparator(self):
        comparator = LibrosaAudioComparator()
        if not comparator.is_available():
            pytest.skip('numpy and librosa are required')
        return comparator

    def test_detect_nonsilent_finds_each_burst(self, comparator):
        spans = [(200, 700), (1000, 1500), (1900, 2800)]
        detected = comparator._detect_nonsilent(_bursts(spans))

        assert len(detected) == len(spans)
        for (start, end), (expected_start, expected_end) in zip(detected, spans):
            # Hanning edges are quieter than the threshold: speech is found slightly inside each burst
            assert expected_start <= start < expected_start + 150
            assert expected_end - 150 < end <= expected_end

    def test_detect_nonsilent_whole_clip_silent(self, comparator):
        assert comparator._detect_nonsilent(np.zeros(SAMPLE_RATE, dtype=np.float32)) == []

    def test_detect_nonsilent_without_pauses(self, comparator):
        time = np.arange(SAMPLE_RATE) / SAMPLE_RATE
        tone = (0.5 * np.sin(2 * np.pi * 440.0 * time)).astype(np.float32)
        assert comparator._detect_nonsilent(tone) == [(0, 1000)]

    def test_detect_nonsilent_shorter_than_window(self, comparator):
        assert comparator._detect_nonsilent(np.ones(SAMPLE_RATE // 10, dtype=np.float32)) == [(0, 100)]

    def test_word_boundaries_fit_word_count(self, comparator):
        samples = _bursts([(200, 700), (1000, 1500), (1900, 2800)])
        assert len(comparator._word_boundaries_from_audio(samples, 3)) == 3
        assert len(comparator._word_boundaries_from_audio(samples, 5)) == 5
        assert comparator._word_boundaries_from_audio(samples, 1)[0][0] >= 200

    def test_chunk_audio_by_seconds(self, comparator):
        chunks = comparator._chunk_audio(np.zeros(SAMPLE_RATE * 5 // 2, dtype=np.float32))
        assert [len(chunk) for chunk in chunks] == [SAMPLE_RATE, SAMPLE_RATE, SAMPLE_RATE // 2]

    @pytest.mark.parametrize('reference_text', ['one two three', ''])
    def test_compare_identical_recordings(self, comparator, tmp_path, reference_text):
        sf = pytest.importorskip('soundfile')
        samples = _bursts([(200, 700), (1000, 1500), (1900, 2800)])
        original, recorded = tmp_path / 'original.wav', tmp_path / 'tmp_1.wav'
        sf.write(original, samples, SAMPLE_RATE)
        sf.write(recorded, samples, SAMPLE_RATE)

        result = comparator.compare_audio(str(original), str(recorded), reference_text)

        assert result and all(item['score'] == pytest.approx(100.0) for item in result)
        assert sorted(path.name for path in tmp_path.iterdir()) == ['original.wav', 'tmp_1.wav']


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
