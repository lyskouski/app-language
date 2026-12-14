# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import io
import logging
import os
import struct

from domain.errors import LocalizedError
from domain.services.document_parser import ParsedDocument
from infrastructure.documents.mobi_parser import (
    MAX_FILE_SIZE,
    MobiDocumentParser,
    MobiFormatError,
)
from infrastructure.documents.pdf_parser import PdfDocumentParser

logger = logging.getLogger(__name__)


_PDF_START = b'%PDF-'
_PDF_END = b'%%EOF'


class Azw4DocumentParser(PdfDocumentParser):
    """
    Parser for Kindle Print Replica books (.azw4): a Mobipocket database wrapping the PDF
    of the printed book. The PDF text is read like a PDF document; the title comes from the
    book header. Files without an embedded PDF are read as Mobipocket books.
    """

    @property
    def format(self) -> str:
        return 'azw4'

    @property
    def extensions(self) -> tuple[str, ...]:
        return ('.azw4',)

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            if os.path.getsize(file_path) > MAX_FILE_SIZE:
                raise MobiFormatError("File too large")
            with open(file_path, 'rb') as stream:
                data = stream.read()
            records, kind = MobiDocumentParser.records(data)
            header = records[0]
            if len(header) >= 14 and struct.unpack_from('>H', header, 12)[0]:
                raise LocalizedError('error_document_protected')
            title = MobiDocumentParser.title(header, kind) if len(header) >= 0x5C else ''
            pdf = self._embedded_pdf(data, len(data) - sum(len(record) for record in records[1:]))
        except LocalizedError:
            raise
        except (OSError, MobiFormatError, struct.error, IndexError) as e:
            logger.warning(f"{file_path}: {e}")
            raise LocalizedError('error_document_unreadable') from e

        if pdf is None:
            document = MobiDocumentParser().parse(file_path)
            return ParsedDocument(content=document.content, format=self.format,
                                  suggested_title=document.suggested_title)
        document = self.parse_pdf(io.BytesIO(pdf), file_path)
        if not title:
            return document
        return ParsedDocument(content=document.content, format=self.format, suggested_title=title)

    @staticmethod
    def _embedded_pdf(data: bytes, records_start: int):
        """The PDF stored in the records after the header: first "%PDF-" up to the last "%%EOF"."""
        start = data.find(_PDF_START, records_start)
        if start < 0:
            return None
        end = data.rfind(_PDF_END, start)
        if end < 0:
            return None
        return data[start:end + len(_PDF_END)] + b'\n'
