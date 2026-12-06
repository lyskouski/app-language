# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from abc import ABC, abstractmethod

from domain.errors import LocalizedError


class TranslationError(LocalizedError):
    """Raised when a translation cannot be obtained."""


class ITranslator(ABC):
    """Translates words and phrases between application locales (e.g. 'PL' -> 'EN')."""

    @abstractmethod
    def translate(self, text: str, locale_from: str, locale_to: str) -> str:
        """Return the translation of `text`; raise TranslationError on failure."""
