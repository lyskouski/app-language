# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import codecs
import os
import re
from typing import Tuple

from domain.errors import LocalizedError
from domain.services.document_parser import ParsedDocument
from infrastructure.documents.html_text import html_to_text_and_title
from infrastructure.documents.plain_text_parser import PlainTextDocumentParser

# <meta charset="..."> or <meta http-equiv="Content-Type" content="text/html; charset=...">
_META_CHARSET = re.compile(rb'<meta[^>]+charset\s*=\s*["\']?\s*([A-Za-z0-9_.:-]+)', re.IGNORECASE)
_XML_ENCODING = re.compile(rb'<\?xml[^>]+encoding\s*=\s*["\']([A-Za-z0-9_.:-]+)', re.IGNORECASE)


class HtmlDocumentParser(PlainTextDocumentParser):
    """
    Parser for saved web pages and HTML books: readable text without markup, scripts and styles.
    The title comes from <title> (or the first <h1>).
    """

    @property
    def format(self) -> str:
        return 'html'

    @property
    def extensions(self) -> Tuple[str, ...]:
        return ('.html', '.htm', '.xhtml')

    def parse(self, file_path: str) -> ParsedDocument:
        with open(file_path, 'rb') as f:
            raw = f.read()

        content, title = html_to_text_and_title(self._decode_html(raw))
        if not content.strip():
            raise LocalizedError('error_document_no_text')
        return ParsedDocument(
            content=content,
            format=self.format,
            suggested_title=title or os.path.splitext(os.path.basename(file_path))[0],
        )

    def _decode_html(self, raw: bytes) -> str:
        # A byte order mark wins; then the encoding declared in the document; then detection
        if raw.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return self._decode(raw)
        head = raw[:4096]
        declared = _META_CHARSET.search(head) or _XML_ENCODING.search(head)
        if declared:
            try:
                return raw.decode(declared.group(1).decode('ascii'))
            except (LookupError, UnicodeDecodeError):
                pass
        return self._decode(raw)
