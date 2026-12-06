# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading HTML documents."""

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.html_parser import HtmlDocumentParser
from infrastructure.documents.html_text import html_to_text_and_title

PAGE = """<!DOCTYPE html>
<html lang="de"><head>
  <meta charset="utf-8">
  <title>Die Verwandlung – Kapitel 1</title>
  <style>body { font: serif }</style><script>var x = "<p>nicht sichtbar</p>";</script>
</head><body>
  <nav><a href="/">Start</a></nav>
  <h1>Erstes Kapitel</h1>
  <p>Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte, fand er sich
     in seinem Bett zu einem ungeheueren Ungeziefer verwandelt.</p>
  <blockquote>»Was ist mit mir geschehen?«</blockquote>
</body></html>"""


class TestHtmlParser:
    def test_reads_text_and_title(self, tmp_path):
        path = tmp_path / "kapitel.html"
        path.write_text(PAGE, encoding="utf-8")
        document = HtmlDocumentParser().parse(str(path))
        assert document.format == "html"
        assert document.suggested_title == "Die Verwandlung – Kapitel 1"
        assert document.content.split("\n\n") == [
            "Start",
            "Erstes Kapitel",
            "Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte, fand er sich "
            "in seinem Bett zu einem ungeheueren Ungeziefer verwandelt.",
            "»Was ist mit mir geschehen?«",
        ]

    def test_title_from_first_heading_then_file_name(self, tmp_path):
        assert html_to_text_and_title("<h2>Teil</h2><h1>Haupttitel</h1><h1>Zweiter</h1>")[1] == "Haupttitel"
        path = tmp_path / "notes.htm"
        path.write_text("<p>Nur Text.</p>", encoding="utf-8")
        assert HtmlDocumentParser().parse(str(path)).suggested_title == "notes"

    @pytest.mark.parametrize("declaration", [
        '<meta charset="windows-1251">',
        '<meta http-equiv="Content-Type" content="text/html; charset=windows-1251">',
    ])
    def test_declared_encoding(self, tmp_path, declaration):
        path = tmp_path / "ru.html"
        path.write_bytes(f"<html><head>{declaration}</head><body><p>Привет, мир</p></body></html>".encode("cp1251"))
        assert HtmlDocumentParser().parse(str(path)).content == "Привет, мир"

    def test_xhtml_with_xml_declaration(self, tmp_path):
        path = tmp_path / "page.xhtml"
        path.write_bytes('<?xml version="1.0" encoding="iso-8859-1"?><html><body><p>Café</p></body></html>'
                         .encode("latin-1"))
        assert HtmlDocumentParser().parse(str(path)).content == "Café"

    def test_undeclared_legacy_encoding_falls_back(self, tmp_path):
        path = tmp_path / "old.html"
        path.write_bytes("<p>Ça va très bien</p>".encode("cp1252"))
        assert HtmlDocumentParser().parse(str(path)).content == "Ça va très bien"

    def test_page_without_text(self, tmp_path):
        path = tmp_path / "empty.html"
        path.write_text("<html><head><title>Leer</title><script>x()</script></head><body> </body></html>",
                        encoding="utf-8")
        with pytest.raises(LocalizedError) as error:
            HtmlDocumentParser().parse(str(path))
        assert error.value.key == "error_document_no_text"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert registry.file_patterns() == ["*.epub", "*.htm", "*.html", "*.md", "*.pdf", "*.txt", "*.xhtml"]
        path = tmp_path / "page.HTM"
        path.write_text(PAGE, encoding="utf-8")
        assert registry.parse(str(path)).format == "html"
