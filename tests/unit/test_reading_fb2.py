# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading FictionBook (FB2) books."""

import zipfile

import pytest

from domain.errors import LocalizedError
from domain.services.document_parser import UnsupportedDocumentFormatError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.fb2_parser import Fb2DocumentParser

BOOK = """<?xml version="1.0" encoding="{encoding}"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
  <description>
    <title-info>
      <author><first-name>Михаил</first-name><last-name>Булгаков</last-name></author>
      <book-title>Мастер и Маргарита</book-title>
      <annotation><p>Аннотация не входит в текст.</p></annotation>
    </title-info>
  </description>
  <body>
    <title><p>Часть первая</p></title>
    <section>
      <title><p>Глава 1</p><p>Никогда не разговаривайте с неизвестными</p></title>
      <epigraph><p>…так кто ж ты, наконец?</p><text-author>Гёте. «Фауст»</text-author></epigraph>
      <p>Однажды весною, в час <emphasis>небывало</emphasis> жаркого заката,
         в Москве<a l:href="#n1" type="note">1</a>, на Патриарших прудах…</p>
      <empty-line/>
      <image l:href="#cover.jpg"/>
      <poem><stanza><v>Первая строка</v><v>Вторая строка</v></stanza></poem>
      <cite><p>Цитата.</p></cite>
      <table><tr><th>Слово</th><td>значение</td></tr></table>
    </section>
  </body>
  <body name="notes"><section id="n1"><p>Сноска не входит в текст.</p></section></body>
  <binary id="cover.jpg" content-type="image/jpeg">AAAA</binary>
</FictionBook>"""

EXPECTED = [
    "Часть первая",
    "Глава 1\nНикогда не разговаривайте с неизвестными",
    "…так кто ж ты, наконец?",
    "Гёте. «Фауст»",
    "Однажды весною, в час небывало жаркого заката, в Москве[1], на Патриарших прудах…",
    "Первая строка\nВторая строка",
    "Цитата.",
    "Слово   значение",
]


def write_book(path, encoding="utf-8"):
    path.write_bytes(BOOK.format(encoding=encoding).encode(encoding))
    return path


class TestFb2Parser:
    @pytest.mark.parametrize("encoding", ["utf-8", "windows-1251"])
    def test_reads_main_body(self, tmp_path, encoding):
        document = Fb2DocumentParser().parse(str(write_book(tmp_path / "master.fb2", encoding)))
        assert document.format == "fb2"
        assert document.suggested_title == "Мастер и Маргарита"
        assert document.content.split("\n\n") == EXPECTED

    def test_zipped_book(self, tmp_path):
        path = tmp_path / "master.fb2.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("readme.txt", "ignored")
            archive.writestr("master.fb2", BOOK.format(encoding="utf-8").encode("utf-8"))
        assert Fb2DocumentParser().parse(str(path)).content.split("\n\n") == EXPECTED

    def test_title_falls_back_to_file_name(self, tmp_path):
        path = tmp_path / "Bulgakov.fb2.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("b.fb2", BOOK.format(encoding="utf-8").replace("<book-title>Мастер и Маргарита</book-title>", ""))
        assert Fb2DocumentParser().parse(str(path)).suggested_title == "Bulgakov"

    @pytest.mark.parametrize("content, key", [
        (b"<FictionBook><body><p>broken", "error_document_unreadable"),
        (b"<html><body><p>Not a book</p></body></html>", "error_document_unreadable"),
        (b'<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><body><section/></body></FictionBook>',
         "error_document_no_text"),
    ])
    def test_errors(self, tmp_path, content, key):
        path = tmp_path / "bad.fb2"
        path.write_bytes(content)
        with pytest.raises(LocalizedError) as error:
            Fb2DocumentParser().parse(str(path))
        assert error.value.key == key

    def test_zip_without_book(self, tmp_path):
        path = tmp_path / "empty.fb2.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("readme.txt", "no book")
        with pytest.raises(LocalizedError) as error:
            Fb2DocumentParser().parse(str(path))
        assert error.value.key == "error_document_unreadable"


class TestRegistryWithCompoundExtension:
    def test_fb2_zip_selected_but_plain_zip_rejected(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.fb2" in registry.file_patterns() and "*.fb2.zip" in registry.file_patterns()
        assert {"EPUB", "FB2", "HTML", "MD", "PDF", "TXT"} <= set(registry.format_names())

        path = tmp_path / "Book.FB2.ZIP"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("book.fb2", BOOK.format(encoding="utf-8"))
        assert registry.parse(str(path)).format == "fb2"

        with pytest.raises(UnsupportedDocumentFormatError):
            registry.parse(str(tmp_path / "archive.zip"))
