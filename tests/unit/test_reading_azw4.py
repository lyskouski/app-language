# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading Kindle Print Replica books (.azw4: Mobipocket database with an embedded PDF)."""

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.azw4_parser import Azw4DocumentParser
from test_reading_mobi import BOOK_HTML, BOOK_TEXT, mobi_header, palm_database, split
from test_reading_pdf import PAGE_1, make_pdf

STUB = b"<html><body></body></html>"


def pdf_bytes(tmp_path, pages, title=None):
    return make_pdf(tmp_path / "embedded.pdf", pages, title=title).read_bytes()


def print_replica(pdf, exth_title=None, chunk=4096, encryption=0):
    """Record 0, a stub text record, the PDF over several resource records, an end-of-file record."""
    records = [mobi_header(len(STUB), 1, compression=1, exth_title=exth_title, encryption=encryption), STUB]
    return palm_database(records + split(pdf, chunk) + [b"\xe9\x8e\r\n"])


def write(path, data):
    path.write_bytes(data)
    return str(path)


class TestAzw4DocumentParser:

    def test_embedded_pdf_with_book_title(self, tmp_path):
        pdf = pdf_bytes(tmp_path, [PAGE_1, ["Zweite Seite."]], title="PDF title")
        path = write(tmp_path / "book.azw4", print_replica(pdf, exth_title="Die Verwandlung".encode("utf-8"), chunk=300))
        document = Azw4DocumentParser().parse(path)
        paragraphs = document.content.split("\n\n")
        assert paragraphs[0].startswith("Als Gregor Samsa eines Morgens")
        assert "Menschenzimmer" in paragraphs[2] and paragraphs[-1] == "Zweite Seite."
        assert document.format == "azw4" and document.suggested_title == "Die Verwandlung"

    def test_pdf_title_when_the_header_has_none(self, tmp_path):
        pdf = pdf_bytes(tmp_path, [["Nur eine Zeile."]], title="PDF title")
        records = [mobi_header(len(STUB), 1, compression=1, name=b""), STUB, pdf]
        document = Azw4DocumentParser().parse(write(tmp_path / "replica.azw4", palm_database(records)))
        assert document.content == "Nur eine Zeile."
        assert document.suggested_title == "PDF title"

    def test_header_text_is_not_taken_for_the_pdf(self, tmp_path):
        # "%PDF-" in record 0 (the book name) must not be taken for the embedded file
        pdf = pdf_bytes(tmp_path, [["Inhalt."]])
        records = [mobi_header(len(STUB), 1, compression=1, name=b"%PDF-1.4 %%EOF"), STUB, pdf]
        document = Azw4DocumentParser().parse(write(tmp_path / "x.azw4", palm_database(records)))
        assert document.content == "Inhalt."

    def test_book_without_pdf_is_read_as_mobi(self, tmp_path):
        raw = BOOK_HTML.encode("utf-8")
        chunks = split(raw, 100)
        records = [mobi_header(len(raw), len(chunks), compression=1, exth_title=b"Reflowable")] + chunks
        document = Azw4DocumentParser().parse(write(tmp_path / "book.azw4", palm_database(records)))
        assert document.content.split("\n\n") == BOOK_TEXT
        assert document.format == "azw4" and document.suggested_title == "Reflowable"

    def test_encrypted_book(self, tmp_path):
        data = print_replica(pdf_bytes(tmp_path, [["Text."]]), encryption=2)
        with pytest.raises(LocalizedError) as error:
            Azw4DocumentParser().parse(write(tmp_path / "drm.azw4", data))
        assert error.value.key == "error_document_protected"

    def test_pdf_without_text(self, tmp_path):
        data = print_replica(pdf_bytes(tmp_path, [[]]))
        with pytest.raises(LocalizedError) as error:
            Azw4DocumentParser().parse(write(tmp_path / "scan.azw4", data))
        assert error.value.key == "error_pdf_no_text"

    @pytest.mark.parametrize("data", [b"", b"%PDF-1.4 not a palm database" * 4, palm_database([b"rec"], kind=b"BOOKPDF!")])
    def test_unreadable(self, tmp_path, data):
        with pytest.raises(LocalizedError) as error:
            Azw4DocumentParser().parse(write(tmp_path / "broken.azw4", data))
        assert error.value.key == "error_document_unreadable"

    def test_broken_embedded_pdf(self, tmp_path):
        data = print_replica(b"%PDF-1.4\nnot really a pdf\n%%EOF")
        with pytest.raises(LocalizedError) as error:
            Azw4DocumentParser().parse(write(tmp_path / "broken.azw4", data))
        assert error.value.key == "error_pdf_unreadable"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.azw4" in registry.file_patterns()
        assert "AZW4" in registry.format_names()
        assert registry.is_supported("Book.AZW4")
