# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading PDF documents."""

import pytest
from pypdf import PdfReader, PdfWriter

from domain.errors import LocalizedError
from infrastructure.documents.pdf_parser import PdfDocumentParser
from infrastructure.di.container import DependencyContainer


def make_pdf(path, pages, title=None):
    """Write a minimal PDF: each page is a list of text lines (Latin-1, Helvetica)."""
    objects = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    pages_id = len(objects) + 2 * len(pages) + 1
    page_ids = []
    for lines in pages:
        ops = [b"BT /F1 11 Tf 14 TL 50 780 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(b"(" + escaped.encode("latin-1") + b") Tj T*")
        ops.append(b"ET")
        stream = b"\n".join(ops)
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page_ids.append(add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (pages_id, font, content)
        ))
    kids = b" ".join(b"%d 0 R" % i for i in page_ids)
    assert add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(page_ids))) == pages_id
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    info = add(b"<< /Title (%s) >>" % title.encode("latin-1")) if title else None

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    trailer = b"/Size %d /Root %d 0 R" % (len(objects) + 1, catalog)
    if info:
        trailer += b" /Info %d 0 R" % info
    out += b"trailer\n<< " + trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % xref
    path.write_bytes(bytes(out))
    return path


PAGE_1 = [
    "Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte, fand er",
    "sich in seinem Bett zu einem ungeheueren Ungeziefer verwandelt. Er lag auf",
    "seinem panzerartig harten Rücken und sah, wenn er den Kopf ein wenig hob,",
    "seinen gewölbten, braunen, von bogenförmigen Versteifungen geteilten",
    "Bauch.",
    "»Was ist mit mir geschehen?«, dachte er.",
    "Es war kein Traum. Sein Zimmer, ein richtiges, nur etwas zu kleines Men-",
    "schenzimmer, lag ruhig zwischen den vier wohlbekannten Wänden.",
]


class TestPdfParser:
    def test_extracts_and_reflows_text(self, tmp_path):
        path = make_pdf(tmp_path / "verwandlung.pdf", [PAGE_1, ["Zweite Seite."]], title="Die Verwandlung")
        document = PdfDocumentParser().parse(str(path))

        assert document.format == "pdf"
        assert document.suggested_title == "Die Verwandlung"
        paragraphs = document.content.split("\n\n")
        assert paragraphs[0].startswith("Als Gregor Samsa eines Morgens aus unruhigen Träumen erwachte, fand er sich")
        assert paragraphs[0].endswith("Versteifungen geteilten Bauch.")
        assert paragraphs[1] == "»Was ist mit mir geschehen?«, dachte er."
        assert "Menschenzimmer" in paragraphs[2]  # hyphenation at line end joined
        assert paragraphs[-1] == "Zweite Seite."

    def test_reflow_headings_bullets_contents_and_ligatures(self):
        page = "\n".join([
            "Introduction",
            "This line of the first paragraph is long enough to reach the right margin of",
            "the page, and the paragraph continues on this line with a signiﬁcant word.",
            "• first item",
            "• second item that is long enough to fill the whole line up to the margin of",
            "the page",
            "2.1 Conversion . . . . . . . . . . . . . . . . . . . . . . . . . 4",
        ])
        assert PdfDocumentParser.reflow(page).split("\n\n") == [
            "Introduction",
            "This line of the first paragraph is long enough to reach the right margin of "
            "the page, and the paragraph continues on this line with a significant word.",
            "• first item",
            "• second item that is long enough to fill the whole line up to the margin of the page",
            "2.1 Conversion … 4",
        ]

    def test_title_falls_back_to_file_name(self, tmp_path):
        path = make_pdf(tmp_path / "notes.pdf", [["Text."]], title="notes.docx")
        assert PdfDocumentParser().parse(str(path)).suggested_title == "notes"

    def test_pdf_without_text_layer(self, tmp_path):
        path = make_pdf(tmp_path / "scan.pdf", [[]])
        with pytest.raises(LocalizedError) as error:
            PdfDocumentParser().parse(str(path))
        assert error.value.key == "error_pdf_no_text"

    def test_password_protected_pdf(self, tmp_path):
        writer = PdfWriter(clone_from=PdfReader(make_pdf(tmp_path / "plain.pdf", [["Geheim."]])))
        writer.encrypt("secret", algorithm="RC4-128")
        path = tmp_path / "secret.pdf"
        with open(path, "wb") as f:
            writer.write(f)
        with pytest.raises(LocalizedError) as error:
            PdfDocumentParser().parse(str(path))
        assert error.value.key == "error_pdf_encrypted"

    def test_broken_file(self, tmp_path):
        path = tmp_path / "broken.pdf"
        path.write_bytes(b"not a pdf at all")
        with pytest.raises(LocalizedError) as error:
            PdfDocumentParser().parse(str(path))
        assert error.value.key == "error_pdf_unreadable"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert registry.file_patterns() == ["*.epub", "*.md", "*.pdf", "*.txt"]
