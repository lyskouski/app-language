# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import re
from typing import BinaryIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from domain.errors import LocalizedError
from domain.services.document_parser import IDocumentParser, ParsedDocument

logger = logging.getLogger(__name__)


# pypdf reports recoverable structure problems of real-world files as warnings
logging.getLogger('pypdf').setLevel(logging.ERROR)

# "Men-\nschenzimmer, lag" -> "Menschenzimmer,\nlag": joins the word, keeps the line structure
_HYPHENATED = re.compile(r'(\w)[-\u00ad]\n(\w+[^\s]*)[ \t]*')
_SENTENCE_END = ('.', '!', '?', ':', '…', '"', '»', '”', ')')
_BULLET = re.compile(r'^[•●◦▪■‣–—]\s*')
# Table of contents entries: "2.1 Conversion . . . . . . 4" or "Conversion ........ 4"
_DOT_LEADER = re.compile(r'\s*(?:\.\s?){4,}\s*')
_LIGATURES = str.maketrans({'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl', 'ﬅ': 'st', 'ﬆ': 'st'})

# Relative to the longest line of the page: shorter lines end a paragraph (or are headings)
SHORT_LINE = 0.6
# A line ending a sentence closes a paragraph when it stops before the right margin
SENTENCE_LINE = 0.85


class PdfDocumentParser(IDocumentParser):
    """
    Parser for PDF documents with a text layer (scanned pages without OCR have no text).
    PDF text comes as visual lines: lines are re-flowed into paragraphs and
    words hyphenated at the end of a line are joined.
    """

    @property
    def format(self) -> str:
        return 'pdf'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.pdf',)

    def parse(self, file_path: str) -> ParsedDocument:
        return self.parse_pdf(file_path, file_path)

    def parse_pdf(self, source: str | BinaryIO, file_path: str) -> ParsedDocument:
        """Parse a PDF from a path or a binary stream (a PDF embedded in another file)."""
        try:
            reader = PdfReader(source)
            if reader.is_encrypted and not reader.decrypt(''):
                raise LocalizedError('error_pdf_encrypted')
            pages = [page.extract_text() or '' for page in reader.pages]
            title = self._metadata_title(reader)
        except LocalizedError:
            raise
        except (PdfReadError, ValueError, KeyError, TypeError, OSError) as e:
            logger.warning(f"{file_path}: {e}")
            if 'decrypt' in str(e).lower() or 'encrypt' in str(e).lower():
                raise LocalizedError('error_pdf_encrypted') from e
            raise LocalizedError('error_pdf_unreadable') from e

        content = '\n\n'.join(filter(None, (self.reflow(page) for page in pages))).strip()
        if not content:
            raise LocalizedError('error_pdf_no_text')

        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    @staticmethod
    def reflow(page_text: str) -> str:
        """
        Join visual lines into paragraphs. A paragraph ends at an empty line, a short line
        (heading, last line of a paragraph), a sentence end before the right margin,
        a table of contents entry; a bullet starts a new paragraph.
        """
        text = page_text.replace('\r\n', '\n').replace('\r', '\n').translate(_LIGATURES)
        text = _HYPHENATED.sub(lambda m: m.group(1) + m.group(2) + '\n', text)
        lines = [re.sub(r'[ \t]{2,}', ' ', line.strip()) for line in text.split('\n')]
        width = PdfDocumentParser._text_width(lines)

        paragraphs: list[str] = []
        current: list[str] = []

        def close():
            if current:
                paragraphs.append(' '.join(current))
                current.clear()

        for line in lines:
            if not line:
                close()
                continue
            if _BULLET.match(line):
                close()
                line = _BULLET.sub('• ', line)
            leader = _DOT_LEADER.search(line)
            if leader:
                line = _DOT_LEADER.sub(' … ', line)
            current.append(line)
            if (leader or len(line) < width * SHORT_LINE
                    or (line.endswith(_SENTENCE_END) and len(line) < width * SENTENCE_LINE)):
                close()
        close()
        return '\n\n'.join(paragraphs)

    @staticmethod
    def _text_width(lines: list[str]) -> int:
        """Typical full line length: a high percentile, robust to a few overlong lines."""
        lengths = sorted(len(line) for line in lines if line)
        if not lengths:
            return 0
        return lengths[min(len(lengths) - 1, int(len(lengths) * 0.9))]

    @staticmethod
    def _metadata_title(reader: PdfReader) -> str:
        try:
            title = (reader.metadata.title or '') if reader.metadata else ''
        except Exception:
            return ''
        title = str(title).strip()
        # Producers often store file names or placeholders instead of real titles
        if not title or title.lower() in ('untitled', 'microsoft word'):
            return ''
        if title.lower().endswith(('.doc', '.docx', '.pdf', '.odt', '.txt')):
            return ''
        return title
