# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for VocabularyService."""

from unittest.mock import Mock

import pytest

from application.services.vocabulary_service import VocabularyService
from domain.entities.vocabulary_item import VocabularyItem
from domain.use_cases.vocabulary_use_cases import ShuffleVocabularyUseCase


def _items(count):
    return [VocabularyItem(f"word{i}", f"palabra{i}") for i in range(count)]


class TestVocabularyService:
    """Integration tests for VocabularyService."""

    def test_set_items_and_prepare_study_set(self):
        """Test preparing a study set limited from the given items."""
        service = VocabularyService(ShuffleVocabularyUseCase())
        service.set_items(_items(50))

        study_set = service.prepare_study_set(limit=25)

        assert len(study_set) == 25
        assert all(isinstance(item, VocabularyItem) for item in study_set)

    def test_get_current_study_set(self):
        """Test getting the current study set."""
        service = VocabularyService(ShuffleVocabularyUseCase())
        service.set_items([VocabularyItem("hello", "hola")])
        service.prepare_study_set(limit=10)

        result = service.get_current_study_set()

        assert len(result) == 1
        assert result[0].origin == "hello"

    def test_set_items_copies_the_list(self):
        """Test that later changes of the caller's list do not leak into the service."""
        items = _items(3)
        service = VocabularyService(ShuffleVocabularyUseCase())
        service.set_items(items)
        items.clear()

        assert len(service.prepare_study_set(limit=10)) == 3

    def test_mark_item_correct_with_profiler(self):
        """Test marking item correct when profiler is available."""
        mock_profiler = Mock()
        service = VocabularyService(ShuffleVocabularyUseCase(), mock_profiler)

        item = VocabularyItem("hello", "hola")
        service.mark_item_correct(item)

        mock_profiler.mark_positive.assert_called_once_with(item)

    def test_prepare_study_set_with_force_shuffle(self):
        """Test force shuffle bypasses ML profiler."""
        mock_profiler = Mock()
        service = VocabularyService(ShuffleVocabularyUseCase(), mock_profiler)
        service.set_items(_items(50))

        study_set = service.prepare_study_set(limit=25, force_shuffle=True)

        mock_profiler.get_prioritized_items.assert_not_called()
        assert len(study_set) == 25

    def test_prepare_study_set_with_profiler(self):
        """Test ML profiler is used when available and not forced to shuffle."""
        mock_profiler = Mock()
        test_items = _items(50)
        mock_profiler.get_prioritized_items.return_value = test_items[:25]
        service = VocabularyService(ShuffleVocabularyUseCase(), mock_profiler)
        service.set_items(test_items)

        study_set = service.prepare_study_set(limit=25, force_shuffle=False)

        mock_profiler.get_prioritized_items.assert_called_once_with(test_items, 25)
        assert len(study_set) <= 25


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
