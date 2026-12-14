# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for the "Reading" game: documents, storage, translation and dictionary."""

import pytest

from application.services.reading_service import ReadingService
from domain.entities.reading_text import ReadingText
from domain.errors import LocalizedError
from domain.services.document_parser import UnsupportedDocumentFormatError
from domain.services.document_parser_registry import DocumentParserRegistry
from domain.services.translator import ITranslator, TranslationError
from infrastructure.documents.markdown_parser import MarkdownDocumentParser
from infrastructure.documents.plain_text_parser import PlainTextDocumentParser
from infrastructure.persistence.database_connection import DatabaseConnection
from infrastructure.persistence.sqlite_config_repository import (
    GAME_TYPES,
    SQLiteConfigRepository,
)
from infrastructure.persistence.sqlite_reading_text_repository import (
    SQLiteReadingTextRepository,
)
from infrastructure.persistence.sqlite_vocabulary_repository import (
    SQLiteVocabularyRepository,
)
from infrastructure.translation.google_translator import (
    GoogleTranslator,
    to_google_language,
)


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


def test_title_length_is_limited():
    ReadingText(title="T" * 80, format="txt", category_id=1, content="x")
    with pytest.raises(LocalizedError) as error:
        ReadingText(title="T" * 81, format="txt", category_id=1, content="x")
    assert error.value.key == "error_title_too_long"
    assert str(error.value) == "Title must be at most 80 characters"


def test_fit_title():
    long_title = "Die Verwandlung und andere Erzählungen aus dem Nachlass des Schriftstellers Franz Kafka"
    fitted = ReadingService.fit_title(long_title)
    assert len(fitted) <= 80 and fitted.endswith("…")
    assert fitted == "Die Verwandlung und andere Erzählungen aus dem Nachlass des Schriftstellers…"
    assert ReadingService.fit_title("  Short   title ") == "Short title"
    assert len(ReadingService.fit_title("x" * 200)) == 80  # no spaces: hard cut


def test_completeness_of_entity():
    text = ReadingText(title="T", format="txt", category_id=1, content="x")
    assert text.completeness == 0.0
    text.page_count, text.pages_read = 4, 1
    assert text.completeness == 0.25


def test_progress_patch_upgrades_existing_table(tmp_path):
    import importlib.util
    import os
    import sqlite3

    patch_path = os.path.join(os.path.dirname(__file__), "..", "..", "src", "patches",
                              "2026_12_06__reading_progress.py")
    spec = importlib.util.spec_from_file_location("reading_progress_patch", patch_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    conn = sqlite3.connect(str(tmp_path / "old.db"))
    conn.execute("""CREATE TABLE reading_texts (id INTEGER PRIMARY KEY, category_id INTEGER, title TEXT,
                    description TEXT, format TEXT, source_name TEXT, content TEXT, position INTEGER DEFAULT 0)""")
    long_text = "\n\n".join(["word " * 100] * 30)
    conn.execute("INSERT INTO reading_texts (id, content, position) VALUES (1, ?, 0), (2, ?, 2)",
                 (long_text, long_text))
    module.patch_add_reading_progress(conn)
    module.patch_add_reading_progress(conn)  # idempotent

    pages = len(ReadingService.paginate(long_text))
    rows = conn.execute("SELECT id, page_count, pages_read FROM reading_texts ORDER BY id").fetchall()
    assert rows == [(1, pages, 0), (2, pages, 3)]


def test_reading_is_first_game():
    first = sorted(GAME_TYPES, key=lambda game: game['display_order'])[0]
    assert first['i18n_key'] == 'game_reading'
    assert first['route_screen'] == 'reading_library_screen'


class TestPlainTextParser:
    def test_decodes_utf8_and_normalizes_newlines(self, tmp_path):
        path = tmp_path / "story.txt"
        path.write_bytes("Grüß Gott\r\nZeile zwei\r\n".encode())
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


MARKDOWN = """---
author: Franz Kafka
---
# Die Verwandlung

Als **Gregor Samsa** eines _Morgens_ aus [unruhigen](https://example.com) Träumen erwachte.
Datei: my_file_name.txt, Preis: 2 * 3 * 4

> Was ist mit mir geschehen?

- erstes Kapitel
* [x] zweites Kapitel

![Käfer](kaefer.png) <br/> `Code` und ~~alt~~ \\*kein Stern\\*

| Wort | Bedeutung |
|------|-----------|
| Haus | house |

---

```python
print("**nicht formatiert**")
```

Untertitel
----------
<!-- versteckt -->
[ref]: https://example.com
"""


class TestMarkdownParser:
    def test_converts_markdown_to_readable_text(self):
        content, title = MarkdownDocumentParser.to_plain_text(MARKDOWN)
        assert title == "Die Verwandlung"
        assert content.splitlines() == [
            "Die Verwandlung",
            "",
            "Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte.",
            "Datei: my_file_name.txt, Preis: 2 * 3 * 4",
            "",
            "Was ist mit mir geschehen?",
            "",
            "• erstes Kapitel",
            "• zweites Kapitel",
            "",
            "Käfer  Code und alt *kein Stern*",
            "",
            "Wort   Bedeutung",
            "Haus   house",
            "",
            "print(\"**nicht formatiert**\")",
            "",
            "Untertitel",
        ]

    def test_parse_uses_file_name_without_heading(self, tmp_path):
        path = tmp_path / "notes.md"
        path.write_text("## Kapitel\n\nText", encoding="utf-8")
        document = MarkdownDocumentParser().parse(str(path))
        assert (document.format, document.suggested_title, document.content) == ("md", "notes", "Kapitel\n\nText")

    def test_setext_title(self):
        assert MarkdownDocumentParser.to_plain_text("Titel\n=====\n\nText") == ("Titel\n\nText", "Titel")

    def test_import_markdown_through_service(self, db, category_id, tmp_path):
        service = ReadingService(
            SQLiteReadingTextRepository(db),
            DocumentParserRegistry([PlainTextDocumentParser(), MarkdownDocumentParser()]),
            FakeTranslator(),
            SQLiteVocabularyRepository(db),
        )
        path = tmp_path / "book.md"
        path.write_text("# Buch\n\n*Text*", encoding="utf-8")
        text = service.import_document(category_id, str(path))
        assert (text.title, text.format, service.get_text(text.id).content) == ("Buch", "md", "Buch\n\nText")
        assert service.file_patterns() == ["*.md", "*.txt"]


class TestDocumentParserRegistry:
    def test_selects_parser_by_extension(self, tmp_path):
        registry = DocumentParserRegistry([PlainTextDocumentParser()])
        path = tmp_path / "UPPER.TXT"
        path.write_text("text", encoding="utf-8")
        assert registry.is_supported(str(path))
        assert registry.parse(str(path)).content == "text"
        assert registry.file_patterns() == ["*.txt"]

    def test_accepts_single_extension_string(self):
        class SingleExtensionParser(PlainTextDocumentParser):
            @property
            def extensions(self):
                return '.text'

        assert DocumentParserRegistry([SingleExtensionParser()]).file_patterns() == ["*.text"]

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

        repo.update_progress(text_id, 3, 10)
        loaded = repo.get(text_id)
        assert (loaded.position, loaded.page_count, loaded.pages_read) == (3, 10, 4)
        assert len(loaded.content) == 500

    def test_progress_keeps_furthest_page(self, db, category_id):
        repo = SQLiteReadingTextRepository(db)
        text_id = repo.add(ReadingText(title="T", format="txt", category_id=category_id, content="text"))
        repo.update_progress(text_id, 7, 10)
        repo.update_progress(text_id, 2, 10)  # going back does not reduce completeness
        listed = repo.list_by_category(category_id)[0]
        assert (listed.position, listed.pages_read, listed.completeness) == (2, 8, 0.8)
        repo.update_progress(text_id, 9, 10)
        assert repo.get(text_id).completeness == 1.0
        repo.update_progress(text_id, 4, 5)  # fewer pages after re-pagination: capped
        assert repo.get(text_id).completeness == 1.0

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

    def test_import_counts_pages_and_tracks_completeness(self, service, category_id, tmp_path):
        path = tmp_path / "long.txt"
        path.write_text("\n\n".join(["word " * 100] * 30), encoding="utf-8")
        text = service.import_document(category_id, str(path))
        pages = len(ReadingService.paginate(service.get_text(text.id).content))
        assert pages > 1 and text.page_count == pages
        assert service.list_texts(category_id)[0].completeness == 0.0  # never opened

        service.save_progress(text.id, 0, pages)
        assert service.list_texts(category_id)[0].completeness == pytest.approx(1 / pages)
        service.save_progress(text.id, pages + 5, pages)  # out of range: last page
        assert service.list_texts(category_id)[0].completeness == 1.0

    def test_import_shortens_long_titles(self, service, category_id, tmp_path):
        path = tmp_path / ("very long file name " * 6).strip().replace(" ", "_")
        path = path.with_suffix(".txt")
        path.write_text("Text.", encoding="utf-8")
        assert len(service.import_document(category_id, str(path)).title) <= 80
        typed = service.import_document(category_id, str(path), "word " * 30)
        assert len(typed.title) <= 80 and typed.title.endswith("…")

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

    @pytest.mark.parametrize("phrase, name", [
        ("Haus", "Haus.mp3"),  # same cache file as the other games
        ("Straße", "Straße.mp3"),
        ("guten   Morgen", "guten Morgen.mp3"),
        ("こんにちは", "こんにちは.mp3"),
    ])
    def test_audio_file_name_of_words(self, phrase, name):
        assert ReadingService.audio_file_name(phrase) == name

    @pytest.mark.parametrize("phrase", [
        "and/or", "a\\b", "what?", 'say "hi"', "a:b", "x*y", "<tag>", "pipe|d", "..", ".hidden", "end.",
        "word " * 20, "",
    ])
    def test_audio_file_name_of_unsafe_or_long_phrases_is_hashed(self, phrase):
        name = ReadingService.audio_file_name(phrase)
        assert name.startswith("phrase_") and name.endswith(".mp3") and len(name) == len("phrase_") + 40 + 4
        assert ReadingService.audio_file_name(phrase) == name  # stable: the cache is reused
        assert name != ReadingService.audio_file_name(phrase + "x")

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
