# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Tests for reading Word (.docx) documents."""

import zipfile

import pytest

from domain.errors import LocalizedError
from infrastructure.di.container import DependencyContainer
from infrastructure.documents.docx_parser import DocxDocumentParser

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"')

BODY = """
<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Der Process</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Jemand mußte Josef K. </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>verleumdet</w:t></w:r>
     <w:r><w:t xml:space="preserve"> haben,</w:t><w:tab/><w:t>denn</w:t></w:r>
     <w:del><w:r><w:delText>gelöscht</w:delText></w:r></w:del>
     <w:ins><w:r><w:t xml:space="preserve"> ohne daß</w:t></w:r></w:ins>
     <w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>PAGE</w:instrText></w:r>
     <w:hyperlink><w:r><w:t xml:space="preserve"> er etwas Böses</w:t></w:r></w:hyperlink>
     <w:r><w:br/><w:t>getan hätte.</w:t></w:r></w:p>
<w:p/>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>erster Punkt</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>zweiter Punkt</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Wort</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Bedeutung</w:t></w:r></w:p></w:tc></w:tr>
       <w:tr><w:tc><w:p><w:r><w:t>Gericht</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>court</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:sdt><w:sdtContent><w:p><w:r><w:t>Inhalt eines Steuerelements</w:t></w:r></w:p></w:sdtContent></w:sdt>
<w:p><w:r><mc:AlternateContent><mc:Choice><w:drawing><w:txbxContent><w:p><w:r><w:t>Textfeld</w:t></w:r></w:p></w:txbxContent></w:drawing></mc:Choice>
     <mc:Fallback><w:pict><w:txbxContent><w:p><w:r><w:t>Textfeld</w:t></w:r></w:p></w:txbxContent></w:pict></mc:Fallback></mc:AlternateContent></w:r></w:p>
<w:sectPr/>
"""

EXPECTED = [
    "Der Process",
    "Jemand mußte Josef K. verleumdet haben, denn ohne daß er etwas Böses\ngetan hätte.",
    "• erster Punkt",
    "• zweiter Punkt",
    "Wort   Bedeutung",
    "Gericht   court",
    "Inhalt eines Steuerelements",
    "Textfeld",
]


def make_docx(path, body=BODY, title="Der Process"):
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr("word/document.xml",
                         f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{body}</w:body></w:document>')
        if title is not None:
            package.writestr("docProps/core.xml",
                             '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
                             f'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title>'
                             '</cp:coreProperties>')
    return path


class TestDocxParser:
    def test_reads_document_body(self, tmp_path):
        document = DocxDocumentParser().parse(str(make_docx(tmp_path / "process.docx")))
        assert document.format == "docx"
        assert document.suggested_title == "Der Process"
        assert document.content.split("\n\n") == EXPECTED

    @pytest.mark.parametrize("title", [None, "", "Microsoft Word - Entwurf.doc", "kapitel1.docx"])
    def test_title_placeholders_fall_back_to_file_name(self, tmp_path, title):
        path = make_docx(tmp_path / "Kafka.docx", title=title)
        assert DocxDocumentParser().parse(str(path)).suggested_title == "Kafka"

    def test_password_protected(self, tmp_path):
        path = tmp_path / "secret.docx"
        path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)
        with pytest.raises(LocalizedError) as error:
            DocxDocumentParser().parse(str(path))
        assert error.value.key == "error_document_protected"

    @pytest.mark.parametrize("kind", ["not_zip", "no_document", "broken_xml"])
    def test_unreadable(self, tmp_path, kind):
        path = tmp_path / "broken.docx"
        if kind == "not_zip":
            path.write_bytes(b"plain text")
        else:
            with zipfile.ZipFile(path, "w") as package:
                if kind == "broken_xml":
                    package.writestr("word/document.xml", "<w:document")
        with pytest.raises(LocalizedError) as error:
            DocxDocumentParser().parse(str(path))
        assert error.value.key == "error_document_unreadable"

    def test_document_without_text(self, tmp_path):
        with pytest.raises(LocalizedError) as error:
            DocxDocumentParser().parse(str(make_docx(tmp_path / "empty.docx", body="<w:p/><w:sectPr/>")))
        assert error.value.key == "error_document_no_text"

    def test_registered_in_container(self, tmp_path):
        registry = DependencyContainer(str(tmp_path)).document_parser_registry()
        assert "*.docx" in registry.file_patterns()
        assert "DOCX" in registry.format_names()
