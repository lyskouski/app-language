# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.


import logging

from domain.entities.vocabulary_item import VocabularyItem
from domain.errors import LocalizedError
from domain.repositories.vocabulary_repository import IVocabularyRepository
from infrastructure.persistence.database_connection import DatabaseConnection

logger = logging.getLogger(__name__)


class SQLiteVocabularyRepository(IVocabularyRepository):
    """SQLite-based implementation of the vocabulary repository."""

    def __init__(self, db_connection: DatabaseConnection):
        self._db = db_connection

    def _get_or_create_language_pair(self, locale_from: str, locale_to: str) -> int:
        """
        Get or create language pair ID.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale

        Returns:
            Language pair ID
        """
        # Try to get existing
        row = self._db.fetchone(
            "SELECT id FROM language_pairs WHERE locale_from = ? AND locale_to = ?",
            (locale_from, locale_to)
        )

        if row:
            return row['id']

        # Create new
        cursor = self._db.execute(
            """INSERT INTO language_pairs (locale_from, locale_to, name)
               VALUES (?, ?, ?)""",
            (locale_from, locale_to, f"{locale_from}-{locale_to}")
        )
        self._db.get_connection().commit()
        return cursor.lastrowid

    def load_by_language_pair(self, locale_from: str, locale_to: str, category: str | None = None) -> list[VocabularyItem]:
        """
        Load vocabulary items for a language pair, optionally filtered by category.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale
            category: Optional category filter (verbs, articulation, dictionary, numbers)

        Returns:
            List of vocabulary items
        """
        if category:
            query = """
                SELECT v.id, v.origin, v.translation, v.sound_path, v.image_path, v.category
                FROM vocabulary_items v
                JOIN language_pairs lp ON v.language_pair_id = lp.id
                WHERE lp.locale_from = ? AND lp.locale_to = ? AND v.category = ?
                ORDER BY v.id
            """
            rows = self._db.fetchall(query, (locale_from, locale_to, category))
        else:
            query = """
                SELECT v.id, v.origin, v.translation, v.sound_path, v.image_path, v.category
                FROM vocabulary_items v
                JOIN language_pairs lp ON v.language_pair_id = lp.id
                WHERE lp.locale_from = ? AND lp.locale_to = ?
                ORDER BY v.id
            """
            rows = self._db.fetchall(query, (locale_from, locale_to))

        items = []
        for row in rows:
            try:
                item = VocabularyItem(
                    origin=row['origin'],
                    translation=row['translation'],
                    sound=row['sound_path'],
                    image=row['image_path'],
                    category=row['category'] if 'category' in row.keys() else None
                )
                items.append(item)
            except ValueError as e:
                logger.warning(f"Skipping invalid item: {e}")

        return items

    def save_vocabulary_items(
        self,
        locale_from: str,
        locale_to: str,
        items: list[VocabularyItem],
        replace: bool = True
    ) -> None:
        """
        Save vocabulary items for a language pair.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale
            items: List of vocabulary items
            replace: If True, replace existing items; if False, append
        """
        try:
            with self._db.transaction() as conn:
                # Get or create language pair
                language_pair_id = self._get_or_create_language_pair(locale_from, locale_to)

                # Validate duplicate words within the incoming payload.
                seen_keys = set()
                for item in items:
                    normalized_category = (item.category or '').strip().lower()
                    normalized_origin = item.origin.strip().lower()
                    item_key = (normalized_category, normalized_origin)

                    if item_key in seen_keys:
                        raise LocalizedError(
                            'error_duplicate_word_in_file', category=item.category or '', word=item.origin
                        )

                    seen_keys.add(item_key)

                if replace:
                    # Delete existing items for this language pair
                    conn.execute(
                        "DELETE FROM vocabulary_items WHERE language_pair_id = ?",
                        (language_pair_id,)
                    )
                else:
                    for item in items:
                        normalized_origin = item.origin.strip()

                        if item.category is None:
                            existing = conn.execute(
                                """SELECT id FROM vocabulary_items
                                   WHERE language_pair_id = ?
                                     AND category IS NULL
                                     AND lower(trim(origin)) = lower(?)""",
                                (language_pair_id, normalized_origin)
                            ).fetchone()
                        else:
                            existing = conn.execute(
                                """SELECT id FROM vocabulary_items
                                   WHERE language_pair_id = ?
                                     AND lower(trim(category)) = lower(?)
                                     AND lower(trim(origin)) = lower(?)""",
                                (language_pair_id, item.category.strip(), normalized_origin)
                            ).fetchone()

                        if existing is not None:
                            raise LocalizedError(
                                'error_word_exists', category=item.category or '', word=item.origin
                            )

                # Insert new items
                for item in items:
                    conn.execute(
                        """INSERT INTO vocabulary_items
                           (language_pair_id, origin, translation, sound_path, image_path, category)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            language_pair_id,
                            item.origin,
                            item.translation,
                            item.sound,
                            item.image,
                            item.category
                        )
                    )
        except Exception as e:
            logger.error(f"Failed saving vocabulary: {e}")
            raise

    def update_vocabulary_item(
        self,
        locale_from: str,
        locale_to: str,
        old_item: VocabularyItem,
        new_item: VocabularyItem,
    ) -> int:
        """Replace the stored item matching old_item with new_item; return number of updated rows (0 or 1)."""
        try:
            with self._db.transaction() as conn:
                category_condition = "category IS NULL" if old_item.category is None else "category = ?"
                params = [locale_from, locale_to, old_item.origin, old_item.translation]
                if old_item.category is not None:
                    params.append(old_item.category)

                row = conn.execute(
                    f"""SELECT id, language_pair_id FROM vocabulary_items
                        WHERE language_pair_id = (
                                SELECT id FROM language_pairs WHERE locale_from = ? AND locale_to = ?
                              )
                          AND origin = ? AND translation = ? AND {category_condition}
                        ORDER BY id LIMIT 1""",
                    tuple(params)
                ).fetchone()
                if row is None:
                    return 0

                item_id, language_pair_id = row[0], row[1]

                # The new word must not collide with another word of the same category
                if new_item.category is None:
                    existing = conn.execute(
                        """SELECT id FROM vocabulary_items
                           WHERE language_pair_id = ? AND id != ?
                             AND category IS NULL
                             AND lower(trim(origin)) = lower(?)""",
                        (language_pair_id, item_id, new_item.origin.strip())
                    ).fetchone()
                else:
                    existing = conn.execute(
                        """SELECT id FROM vocabulary_items
                           WHERE language_pair_id = ? AND id != ?
                             AND lower(trim(category)) = lower(?)
                             AND lower(trim(origin)) = lower(?)""",
                        (language_pair_id, item_id, new_item.category.strip(), new_item.origin.strip())
                    ).fetchone()

                if existing is not None:
                    raise LocalizedError(
                        'error_word_exists', category=new_item.category or '', word=new_item.origin
                    )

                cursor = conn.execute(
                    """UPDATE vocabulary_items
                       SET origin = ?, translation = ?, sound_path = ?, image_path = ?, category = ?
                       WHERE id = ?""",
                    (
                        new_item.origin,
                        new_item.translation,
                        new_item.sound,
                        new_item.image,
                        new_item.category,
                        item_id,
                    )
                )
                return cursor.rowcount
        except Exception as e:
            logger.error(f"Failed updating vocabulary item: {e}")
            raise

    def delete_vocabulary_item(
        self,
        locale_from: str,
        locale_to: str,
        origin: str,
        translation: str | None = None,
        category: str | None = None,
    ) -> int:
        """Delete vocabulary item(s) for language pair and return number of deleted rows."""
        try:
            with self._db.transaction() as conn:
                conditions = [
                    "language_pair_id = (SELECT id FROM language_pairs WHERE locale_from = ? AND locale_to = ?)",
                    "origin = ?",
                ]
                params = [locale_from, locale_to, origin]

                if translation is not None:
                    conditions.append("translation = ?")
                    params.append(translation)

                if category is None:
                    conditions.append("category IS NULL")
                else:
                    conditions.append("category = ?")
                    params.append(category)

                query = f"DELETE FROM vocabulary_items WHERE {' AND '.join(conditions)}"
                cursor = conn.execute(query, tuple(params))
                return cursor.rowcount
        except Exception as e:
            logger.error(f"Failed deleting vocabulary item: {e}")
            raise
