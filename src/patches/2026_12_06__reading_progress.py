# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""
Patch: Reading progress (2026-12-06).
Adds page_count and pages_read to reading_texts created before the completeness bar,
counting pages of already imported texts.
"""

import sqlite3

from infrastructure.persistence.database_patches import DatabasePatches


@DatabasePatches.register("add_reading_progress", version="1.0.0")
def patch_add_reading_progress(conn: sqlite3.Connection) -> None:
    """Add reading progress columns and fill them for existing texts."""
    from application.services.reading_service import ReadingService

    cursor = conn.cursor()
    columns = {row[1] for row in cursor.execute("PRAGMA table_info(reading_texts)")}
    if not columns:
        return  # table is created by the schema with all columns

    if 'page_count' not in columns:
        cursor.execute("ALTER TABLE reading_texts ADD COLUMN page_count INTEGER DEFAULT 0")
    if 'pages_read' not in columns:
        cursor.execute("ALTER TABLE reading_texts ADD COLUMN pages_read INTEGER DEFAULT 0")

    rows = cursor.execute(
        "SELECT id, content, position FROM reading_texts WHERE COALESCE(page_count, 0) = 0"
    ).fetchall()
    for text_id, content, position in rows:
        page_count = len(ReadingService.paginate(content or ''))
        # A saved position beyond the first page means the text was read up to it
        pages_read = min(page_count, (position or 0) + 1) if position else 0
        cursor.execute(
            "UPDATE reading_texts SET page_count = ?, pages_read = MAX(COALESCE(pages_read, 0), ?) WHERE id = ?",
            (page_count, pages_read, text_id)
        )
    conn.commit()
