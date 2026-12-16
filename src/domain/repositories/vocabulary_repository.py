# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from abc import ABC, abstractmethod

from domain.entities.vocabulary_item import VocabularyItem


class IVocabularyRepository(ABC):
    """Repository interface for the vocabulary of language pairs (domain defines, infrastructure implements)."""

    @abstractmethod
    def load_by_language_pair(
        self, locale_from: str, locale_to: str, category: str | None = None
    ) -> list[VocabularyItem]:
        """Load the vocabulary of a language pair, optionally of one category only."""

    @abstractmethod
    def save_vocabulary_items(
        self, locale_from: str, locale_to: str, items: list[VocabularyItem], replace: bool = True
    ) -> None:
        """Save items of a language pair: replace its whole vocabulary or append to it."""

    @abstractmethod
    def update_vocabulary_item(
        self, locale_from: str, locale_to: str, old_item: VocabularyItem, new_item: VocabularyItem
    ) -> int:
        """Replace the stored item matching old_item with new_item and return the number updated."""

    @abstractmethod
    def delete_vocabulary_item(
        self,
        locale_from: str,
        locale_to: str,
        origin: str,
        translation: str | None = None,
        category: str | None = None,
    ) -> int:
        """Delete matching item(s) of a language pair and return the number deleted."""
