# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import codecs
import os
from collections.abc import Sequence

from domain.services.document_parser import IDocumentParser, ParsedDocument

_BOMS = (
    (codecs.BOM_UTF32_LE, 'utf-32'),
    (codecs.BOM_UTF32_BE, 'utf-32'),
    (codecs.BOM_UTF8, 'utf-8-sig'),
    (codecs.BOM_UTF16_LE, 'utf-16'),
    (codecs.BOM_UTF16_BE, 'utf-16'),
)


class PlainTextDocumentParser(IDocumentParser):
    """Parser for plain `.txt` files: detects the encoding and normalizes line endings."""

    def __init__(self, fallback_encodings: Sequence[str] = ('utf-8', 'cp1252')):
        self._fallback_encodings = tuple(fallback_encodings)

    @property
    def format(self) -> str:
        return 'txt'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.txt',)

    def parse(self, file_path: str) -> ParsedDocument:
        with open(file_path, 'rb') as f:
            raw = f.read()

        content = self._decode(raw).replace('\r\n', '\n').replace('\r', '\n').strip()
        title = os.path.splitext(os.path.basename(file_path))[0]
        return ParsedDocument(content=content, format=self.format, suggested_title=title)

    def _decode(self, raw: bytes) -> str:
        for bom, encoding in _BOMS:
            if raw.startswith(bom):
                return raw.decode(encoding)
        for encoding in self._fallback_encodings:
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        # latin-1 maps every byte, so a text is always shown (possibly with wrong accents)
        return raw.decode('latin-1')
