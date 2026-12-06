# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Tuple

from domain.errors import LocalizedError


class UnsupportedDocumentFormatError(LocalizedError):
    """Raised when no parser is registered for a document format."""


@dataclass
class ParsedDocument:
    """Plain text extracted from a document, ready to be read."""
    content: str
    format: str
    suggested_title: str = ''


class IDocumentParser(ABC):
    """
    Extracts readable plain text from a document of a specific format.
    Implement one parser per format (txt, epub, fb2, ...) and register it in the parser registry.
    """

    @property
    @abstractmethod
    def format(self) -> str:
        """Short format name stored with the text (e.g. 'txt')."""

    @property
    @abstractmethod
    def extensions(self) -> Tuple[str, ...]:
        """Lower-case file extensions handled by the parser, with leading dot (e.g. ('.txt',))."""

    @abstractmethod
    def parse(self, file_path: str) -> ParsedDocument:
        """Read the file and return its plain text."""
