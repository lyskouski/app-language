# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from abc import ABC, abstractmethod
from typing import List, Optional

from domain.entities.reading_text import ReadingText


class IReadingTextRepository(ABC):
    """Repository interface for texts imported for reading practice."""

    @abstractmethod
    def add(self, text: ReadingText) -> int:
        """Persist a new text and return its id."""

    @abstractmethod
    def list_by_category(self, category_id: int) -> List[ReadingText]:
        """List texts of a category without their content (newest first)."""

    @abstractmethod
    def get(self, text_id: int) -> Optional[ReadingText]:
        """Load a text with its content."""

    @abstractmethod
    def update_progress(self, text_id: int, position: int, page_count: int) -> None:
        """
        Remember the opened page (0-based index) and the number of pages of a text;
        the furthest page reached never decreases.
        """

    @abstractmethod
    def delete(self, text_id: int) -> int:
        """Delete a text; return the number of deleted rows."""
