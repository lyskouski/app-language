# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for the "Reading" game: documents, storage, translation and dictionary."""

import pytest

from application.services.reading_service import ReadingService
from domain.entities.reading_text import ReadingText
from domain.services.document_parser import UnsupportedDocumentFormatError
from domain.services.document_parser_registry import DocumentParserRegistry
from domain.services.translator import ITranslator, TranslationError
from infrastructure.documents.plain_text_parser import PlainTextDocumentParser
from infrastructure.persistence.database_connection import DatabaseConnection
from infrastructure.persistence.sqlite_config_repository import GAME_TYPES, SQLiteConfigRepository
from infrastructure.persistence.sqlite_reading_text_repository import SQLiteReadingTextRepository
from infrastructure.persistence.sqlite_vocabulary_repository import SQLiteVocabularyRepository
from infrastructure.translation.google_translator import GoogleTranslator, to_google_language


class FakeTranslator(ITranslator):
    def __init__(self):
        self.calls = []

    def translate(self, text, locale_from, locale_to):
        self.calls.append((text, locale_from, locale_to))
        return f"<{text}>"


@pytest.fixture
def db(tmp_path):
    return DatabaseConnection(str(tmp_path / "test_tlum.db"))


@pytest.fixture
def category_id(db):
    config = SQLiteConfigRepository(db)
    config.add_language_pair("EN", "DE", "EN-DE")
    return config.add_game_category("EN", "DE", "Books", "Books")


@pytest.fixture
def translator():
    return FakeTranslator()


@pytest.fixture
def service(db, translator):
    return ReadingService(
        SQLiteReadingTextRepository(db),
        DocumentParserRegistry([PlainTextDocumentParser()]),
        translator,
        SQLiteVocabularyRepository(db),
    )


def test_reading_is_first_game():
    first = sorted(GAME_TYPES, key=lambda game: game['display_order'])[0]
    assert first['i18n_key'] == 'game_reading'
    assert first['route_screen'] == 'reading_library_screen'


class TestPlainTextParser:
    def test_decodes_utf8_and_normalizes_newlines(self, tmp_path):
        path = tmp_path / "story.txt"
        path.write_bytes("Grüß Gott\r\nZeile zwei\r\n".encode("utf-8"))
        document = PlainTextDocumentParser().parse(str(path))
        assert document.content == "Grüß Gott\nZeile zwei"
        assert document.format == "txt"
        assert document.suggested_title == "story"

    def test_decodes_utf16_with_bom(self, tmp_path):
        path = tmp_path / "bom.txt"
        path.write_bytes("Привет".encode("utf-16"))
        assert PlainTextDocumentParser().parse(str(path)).content == "Привет"

    def test_falls_back_to_legacy_encoding(self, tmp_path):
        path = tmp_path / "legacy.txt"
        path.write_bytes("café".encode("cp1252"))
        assert PlainTextDocumentParser().parse(str(path)).content == "café"


class TestDocumentParserRegistry:
    def test_selects_parser_by_extension(self, tmp_path):
        registry = DocumentParserRegistry([PlainTextDocumentParser()])
        path = tmp_path / "UPPER.TXT"
        path.write_text("text", encoding="utf-8")
        assert registry.is_supported(str(path))
        assert registry.parse(str(path)).content == "text"
        assert registry.file_patterns() == ["*.txt"]

    def test_rejects_unknown_format(self, tmp_path):
        registry = DocumentParserRegistry([PlainTextDocumentParser()])
        with pytest.raises(UnsupportedDocumentFormatError):
            registry.parse(str(tmp_path / "book.epub"))


class TestReadingTextRepository:
    def test_add_list_get_and_position(self, db, category_id):
        repo = SQLiteReadingTextRepository(db)
        text_id = repo.add(ReadingText(title="T", description="D", format="txt",
                                       category_id=category_id, content="x" * 500))
        listed = repo.list_by_category(category_id)
        assert [(t.id, t.title, t.description, t.format) for t in listed] == [(text_id, "T", "D", "txt")]
        assert len(listed[0].content) == 200  # list returns a preview only

        repo.update_position(text_id, 3)
        loaded = repo.get(text_id)
        assert loaded.position == 3
        assert len(loaded.content) == 500

    def test_deleting_category_removes_texts(self, db, category_id):
        repo = SQLiteReadingTextRepository(db)
        repo.add(ReadingText(title="T", format="txt", category_id=category_id, content="text"))
        SQLiteConfigRepository(db).delete_game_category("EN", "DE", "Books")
        assert repo.list_by_category(category_id) == []


class TestReadingService:
    def test_import_uses_file_name_when_title_empty(self, service, category_id, tmp_path):
        path = tmp_path / "Kafka.txt"
        path.write_text("Als Gregor Samsa eines Morgens erwachte.", encoding="utf-8")
        text = service.import_document(category_id, str(path), "  ", "Novelle")
        assert text.title == "Kafka"
        assert [t.description for t in service.list_texts(category_id)] == ["Novelle"]

    def test_import_rejects_empty_and_missing_files(self, service, category_id, tmp_path):
        empty = tmp_path / "empty.txt"
        empty.write_text("  \n", encoding="utf-8")
        with pytest.raises(ValueError):
            service.import_document(category_id, str(empty))
        with pytest.raises(ValueError, match="File not found"):
            service.import_document(category_id, str(tmp_path / "missing.txt"))

    def test_translate_from_learned_into_native_language(self, service, translator):
        assert service.translate("Haus", "EN", "DE") == "<Haus>"
        assert translator.calls == [("Haus", "DE", "EN")]

    def test_add_to_dictionary_saves_into_category(self, service, db, category_id):
        service.add_to_dictionary("EN", "DE", "Books", '  "Haus,"  ', "house")
        items = SQLiteVocabularyRepository(db).load_by_language_pair("EN", "DE", "Books")
        assert [(i.origin, i.translation, i.category) for i in items] == [("Haus", "house", "Books")]
        with pytest.raises(ValueError, match="already exists"):
            service.add_to_dictionary("EN", "DE", "Books", "haus", "house")

    def test_paginate_splits_at_paragraphs(self):
        content = "\n\n".join(["word " * 100] * 10)
        pages = ReadingService.paginate(content, page_size=1200)
        assert len(pages) > 1
        assert all(len(page) <= 1200 for page in pages)
        assert "".join(pages).replace(" ", "").replace("\n", "") == content.replace(" ", "").replace("\n", "")

    def test_paginate_empty_text_has_one_page(self):
        assert ReadingService.paginate("") == [""]


class _Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _Session:
    def __init__(self, response, responses_by_url=None):
        self.response = response
        self.responses_by_url = responses_by_url or {}
        self.params = None
        self.urls = []

    def get(self, url, params=None, timeout=None):
        self.params = params
        self.urls.append(url)
        return self.responses_by_url.get(url, self.response)


class TestGoogleTranslator:
    def test_joins_translated_chunks(self):
        session = _Session(_Response(200, [[["Good ", "Guten ", None], ["morning", "Morgen", None]], None, "de"]))
        assert GoogleTranslator(session=session).translate("Guten Morgen", "DE", "EN") == "Good morning"
        assert (session.params["sl"], session.params["tl"]) == ("de", "en")

    def test_http_error_raises(self):
        with pytest.raises(TranslationError, match="429"):
            GoogleTranslator(session=_Session(_Response(429, None))).translate("x", "DE", "EN")

    def test_falls_back_to_next_endpoint_and_prefers_it(self):
        primary, fallback = (endpoint.url for endpoint in GoogleTranslator.ENDPOINTS)
        session = _Session(_Response(429, None), {fallback: _Response(200, ["house"])})
        translator = GoogleTranslator(session=session)
        assert translator.translate("Haus", "DE", "EN") == "house"
        assert session.urls == [primary, fallback]
        assert translator.translate("Haus", "DE", "EN") == "house"
        assert session.urls[-1] == fallback and len(session.urls) == 3

    def test_locale_mapping(self):
        assert to_google_language("ZH-TW") == "zh-TW"
        assert to_google_language("PT-BR") == "pt"
        assert to_google_language("BE") == "be"
