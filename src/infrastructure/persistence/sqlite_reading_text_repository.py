# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from typing import List, Optional

from domain.entities.reading_text import ReadingText
from domain.repositories.reading_text_repository import IReadingTextRepository
from infrastructure.persistence.database_connection import DatabaseConnection


class SQLiteReadingTextRepository(IReadingTextRepository):
    """SQLite storage of texts imported for reading practice (table `reading_texts`)."""

    def __init__(self, db_connection: DatabaseConnection):
        self._db = db_connection

    def add(self, text: ReadingText) -> int:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """INSERT INTO reading_texts
                   (category_id, title, description, format, source_name, content,
                    position, page_count, pages_read)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (text.category_id, text.title, text.description, text.format,
                 text.source_name, text.content, text.position, text.page_count, text.pages_read)
            )
            text.id = cursor.lastrowid
        return text.id

    def list_by_category(self, category_id: int) -> List[ReadingText]:
        # Content is replaced with its first characters: the list never needs whole books in memory
        rows = self._db.fetchall(
            """SELECT id, category_id, title, description, format, source_name, position,
                      page_count, pages_read, substr(content, 1, 200) AS content
               FROM reading_texts
               WHERE category_id = ?
               ORDER BY created_at DESC, id DESC""",
            (category_id,)
        )
        return [self._to_entity(row) for row in rows]

    def get(self, text_id: int) -> Optional[ReadingText]:
        row = self._db.fetchone(
            """SELECT id, category_id, title, description, format, source_name, position,
                      page_count, pages_read, content
               FROM reading_texts WHERE id = ?""",
            (text_id,)
        )
        return self._to_entity(row) if row else None

    def update_progress(self, text_id: int, position: int, page_count: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """UPDATE reading_texts
                   SET position = ?,
                       page_count = ?,
                       pages_read = MIN(?, MAX(COALESCE(pages_read, 0), ?))
                   WHERE id = ?""",
                (position, page_count, page_count, position + 1, text_id)
            )

    def delete(self, text_id: int) -> int:
        with self._db.transaction() as conn:
            cursor = conn.execute("DELETE FROM reading_texts WHERE id = ?", (text_id,))
            return cursor.rowcount

    @staticmethod
    def _to_entity(row) -> ReadingText:
        return ReadingText(
            id=row['id'],
            category_id=row['category_id'],
            title=row['title'],
            description=row['description'] or '',
            format=row['format'],
            source_name=row['source_name'] or '',
            position=row['position'] or 0,
            page_count=row['page_count'] or 0,
            pages_read=row['pages_read'] or 0,
            content=row['content'],
        )
