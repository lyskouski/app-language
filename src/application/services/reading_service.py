# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import hashlib
import os
import re
from typing import List, Optional

from domain.entities.reading_text import MAX_TITLE_LENGTH, ReadingText
from domain.entities.vocabulary_item import VocabularyItem
from domain.errors import LocalizedError
from domain.repositories.reading_text_repository import IReadingTextRepository
from domain.repositories.vocabulary_repository import IVocabularyRepository
from domain.services.translator import ITranslator
from domain.services.document_parser_registry import DocumentParserRegistry

# Characters that cannot be part of a file name on some platform
_UNSAFE_FILE_NAME = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
MAX_AUDIO_NAME_LENGTH = 64


class ReadingService:
    """
    Application service for the "Reading" game: importing documents, reading them,
    translating selected fragments and adding them to the category dictionary.
    """

    PAGE_SIZE = 3000

    def __init__(
        self,
        text_repository: IReadingTextRepository,
        parser_registry: DocumentParserRegistry,
        translator: ITranslator,
        vocabulary_repository: IVocabularyRepository,
    ):
        self._texts = text_repository
        self._parsers = parser_registry
        self._translator = translator
        self._vocabulary = vocabulary_repository

    # ===== Documents =====

    def file_patterns(self) -> List[str]:
        return self._parsers.file_patterns()

    def format_names(self) -> List[str]:
        return self._parsers.format_names()

    def import_document(self, category_id: int, file_path: str, title: str = '', description: str = '') -> ReadingText:
        path = (file_path or '').strip()
        if not path:
            raise LocalizedError('error_file_path_required')
        if not os.path.isfile(path):
            raise LocalizedError('error_file_not_found', path=path)

        document = self._parsers.parse(path)
        text = ReadingText(
            category_id=int(category_id),
            title=self.fit_title((title or '').strip() or document.suggested_title),
            description=description,
            format=document.format,
            source_name=os.path.basename(path),
            content=document.content,
            page_count=len(self.paginate(document.content)),
        )
        self._texts.add(text)
        return text

    def list_texts(self, category_id: int) -> List[ReadingText]:
        return self._texts.list_by_category(int(category_id))

    def get_text(self, text_id: int) -> Optional[ReadingText]:
        return self._texts.get(int(text_id))

    def save_progress(self, text_id: int, position: int, page_count: int) -> None:
        """Remember the opened page; the completeness grows up to the furthest page reached."""
        page_count = max(1, int(page_count))
        position = max(0, min(int(position), page_count - 1))
        self._texts.update_progress(int(text_id), position, page_count)

    def delete_text(self, text_id: int) -> int:
        return self._texts.delete(int(text_id))

    @staticmethod
    def fit_title(title: str) -> str:
        """Shorten a title to MAX_TITLE_LENGTH characters, at a word boundary when possible."""
        title = ' '.join((title or '').split())
        if len(title) <= MAX_TITLE_LENGTH:
            return title
        cut = title[:MAX_TITLE_LENGTH - 1]
        if ' ' in cut[MAX_TITLE_LENGTH // 2:]:
            cut = cut.rsplit(' ', 1)[0]
        return cut.rstrip(' ,.;:-') + '…'

    @classmethod
    def paginate(cls, content: str, page_size: int = 0) -> List[str]:
        """Split text into pages at paragraph (or line, or word) boundaries near `page_size`."""
        page_size = page_size or cls.PAGE_SIZE
        pages = []
        rest = (content or '').strip()
        while len(rest) > page_size:
            window = rest[:page_size]
            cut = -1
            for separator in ('\n\n', '\n', '. ', ' '):
                cut = window.rfind(separator)
                if cut > page_size // 2:
                    cut += len(separator)
                    break
                cut = -1
            if cut <= 0:
                cut = page_size
            pages.append(rest[:cut].strip())
            rest = rest[cut:].strip()
        if rest or not pages:
            pages.append(rest)
        return pages

    # ===== Translation & dictionary =====

    def translate(self, phrase: str, locale_from: str, locale_to: str) -> str:
        """Translate a fragment of the text (written in `locale_to`) into `locale_from`."""
        return self._translator.translate(phrase, locale_to, locale_from)

    def add_to_dictionary(self, locale_from: str, locale_to: str, category: str, phrase: str, translation: str) -> None:
        """Add a word or phrase of the learned language with its translation to a category."""
        item = VocabularyItem(
            origin=self.normalize_phrase(phrase),
            translation=(translation or '').strip(),
            category=(category or '').strip() or None,
        )
        self._vocabulary.save_vocabulary_items(locale_from, locale_to, [item], replace=False)

    @staticmethod
    def audio_file_name(phrase: str) -> str:
        """
        Cache file name of the pronunciation of a selected fragment. A word gets the "<word>.mp3"
        name used by the other games (shared cache); long phrases and names a file system
        would refuse are hashed.
        """
        phrase = ' '.join((phrase or '').split())
        if (phrase and len(phrase) <= MAX_AUDIO_NAME_LENGTH and not _UNSAFE_FILE_NAME.search(phrase)
                and not phrase.startswith('.') and not phrase.endswith(('.', ' '))):
            return f"{phrase}.mp3"
        return f"phrase_{hashlib.sha1(phrase.encode('utf-8')).hexdigest()}.mp3"

    @staticmethod
    def normalize_phrase(phrase: str) -> str:
        """Collapse whitespace and strip surrounding punctuation of a selection."""
        collapsed = ' '.join((phrase or '').split())
        return collapsed.strip(' \t\n.,;:!?…"\'«»„“”‘’()[]{}—–-')
