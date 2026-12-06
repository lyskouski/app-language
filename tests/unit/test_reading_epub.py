# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading EPUB books."""

import zipfile

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.epub_parser import EpubDocumentParser
from infrastructure.documents.html_text import html_to_text

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def make_epub(path, chapters, title="Die Verwandlung", spine=True, encryption=None, extra=None):
    """chapters: list of (file name, xhtml body); files are listed in reverse in the manifest."""
    manifest = "\n".join(
        f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>'
        for i, (name, _) in reversed(list(enumerate(chapters)))
    )
    itemrefs = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters))) if spine else ""
    opf = f"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title></metadata>
  <manifest>{manifest}<item id="css" href="style.css" media-type="text/css"/></manifest>
  <spine>{itemrefs}</spine>
</package>"""
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", CONTAINER)
        book.writestr("OEBPS/content.opf", opf)
        book.writestr("OEBPS/style.css", "p { color: red }")
        for name, body in chapters:
            book.writestr(f"OEBPS/{name}", f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>ignored</title><style>p {{}}</style></head>
<body>{body}</body></html>""")
        if encryption:
            book.writestr("META-INF/encryption.xml", f"""<?xml version="1.0"?>
<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#">
  <enc:EncryptedData><enc:EncryptionMethod Algorithm="{encryption}"/>
    <enc:CipherData><enc:CipherReference URI="OEBPS/ch1.xhtml"/></enc:CipherData></enc:EncryptedData>
</encryption>""")
        for name, data in (extra or {}).items():
            book.writestr(name, data)
    return path


CHAPTERS = [
    ("ch1.xhtml", "<h1>Erstes Kapitel</h1><p>Als Gregor Samsa eines Morgens\n   aus unruhigen "
                  "Tr&auml;umen erwachte&#8230;</p><ul><li>eins</li><li>zwei</li></ul>"),
    ("ch2.xhtml", "<h2>Zweites Kapitel</h2><p>Erste Zeile<br/>zweite Zeile</p><script>alert(1)</script>"),
]


class TestHtmlToText:
    def test_blocks_lists_breaks_and_entities(self):
        text = html_to_text("<div><p>A <b>bold</b>\n  word</p><p>x&nbsp;&amp;&lt;y</p>"
                            "<ol><li>one</li></ol><p>line<br>break</p><img alt='Bild'/>"
                            "<table><tr><td>a</td><td>b</td></tr></table><style>.x{}</style></div>")
        assert text.split("\n\n") == ["A bold word", "x &<y", "• one", "line\nbreak", "Bild", "a   b"]

    def test_preformatted_text_is_kept(self):
        assert html_to_text("<pre>  a\n    b</pre>") == "a\n    b"


class TestEpubParser:
    def test_reads_chapters_in_spine_order(self, tmp_path):
        document = EpubDocumentParser().parse(str(make_epub(tmp_path / "book.epub", CHAPTERS)))
        assert document.format == "epub"
        assert document.suggested_title == "Die Verwandlung"
        assert document.content.split("\n\n") == [
            "Erstes Kapitel",
            "Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte…",
            "• eins",
            "• zwei",
            "Zweites Kapitel",
            "Erste Zeile\nzweite Zeile",
        ]

    def test_without_spine_uses_file_order(self, tmp_path):
        document = EpubDocumentParser().parse(str(make_epub(tmp_path / "b.epub", CHAPTERS, spine=False)))
        assert document.content.startswith("Erstes Kapitel")

    def test_title_falls_back_to_file_name(self, tmp_path):
        path = make_epub(tmp_path / "kafka.epub", CHAPTERS, title="")
        assert EpubDocumentParser().parse(str(path)).suggested_title == "kafka"

    def test_font_obfuscation_is_not_drm(self, tmp_path):
        path = make_epub(tmp_path / "fonts.epub", CHAPTERS, encryption="http://www.idpf.org/2008/embedding")
        assert "Gregor Samsa" in EpubDocumentParser().parse(str(path)).content

    @pytest.mark.parametrize("name, kwargs, key", [
        ("drm.epub", {"encryption": "http://www.w3.org/2001/04/xmlenc#aes128-cbc"}, "error_epub_protected"),
        ("empty.epub", {"chapters": [("ch1.xhtml", "<p>  </p>")]}, "error_epub_no_text"),
    ])
    def test_errors(self, tmp_path, name, kwargs, key):
        chapters = kwargs.pop("chapters", CHAPTERS)
        with pytest.raises(LocalizedError) as error:
            EpubDocumentParser().parse(str(make_epub(tmp_path / name, chapters, **kwargs)))
        assert error.value.key == key

    @pytest.mark.parametrize("content", [b"not a zip", None])
    def test_unreadable(self, tmp_path, content):
        path = tmp_path / "broken.epub"
        if content is None:  # a zip without META-INF/container.xml
            with zipfile.ZipFile(path, "w") as book:
                book.writestr("mimetype", "application/epub+zip")
        else:
            path.write_bytes(content)
        with pytest.raises(LocalizedError) as error:
            EpubDocumentParser().parse(str(path))
        assert error.value.key == "error_epub_unreadable"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.epub" in registry.file_patterns()
