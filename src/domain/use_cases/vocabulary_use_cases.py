# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import random

from domain.entities.vocabulary_item import VocabularyItem


class ShuffleVocabularyUseCase:
    """
    Use Case: Shuffle vocabulary items and apply a limit.
    Single Responsibility: Only handles vocabulary shuffling logic.
    """

    def execute(self, items: list[VocabularyItem], limit: int = 25) -> list[VocabularyItem]:
        """Shuffle items and return up to the specified limit."""
        shuffled = items.copy()
        random.shuffle(shuffled)
        return shuffled[:limit]
