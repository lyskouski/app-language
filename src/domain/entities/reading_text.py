# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from dataclasses import dataclass
from typing import Optional

from domain.errors import LocalizedError

MAX_TITLE_LENGTH = 80


@dataclass
class ReadingText:
    """
    Domain Entity representing a text imported for reading practice.

    The text belongs to a category (dictionary) of a language pair; words picked
    while reading are added to that category.
    """
    title: str
    content: str
    format: str
    category_id: int
    description: str = ''
    source_name: str = ''
    position: int = 0
    page_count: int = 0
    pages_read: int = 0
    id: Optional[int] = None

    def __post_init__(self):
        if not self.title or not self.title.strip():
            raise LocalizedError('error_empty_title')
        if len(self.title.strip()) > MAX_TITLE_LENGTH:
            raise LocalizedError('error_title_too_long', max=MAX_TITLE_LENGTH)
        if not self.content or not self.content.strip():
            raise LocalizedError('error_empty_text')
        if not self.format or not self.format.strip():
            raise LocalizedError('error_empty_format')
        self.title = self.title.strip()
        self.description = (self.description or '').strip()
        self.format = self.format.strip().lower()

    @property
    def completeness(self) -> float:
        """Share of the text read (0.0 - 1.0): furthest page reached of all pages."""
        if self.page_count <= 0:
            return 0.0
        return max(0.0, min(1.0, self.pages_read / self.page_count))
