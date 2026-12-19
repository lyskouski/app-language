# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""
Static configuration repository for languages, games, and learning paths.
Replaces JSON file-based configuration with SQLite storage.
"""


import logging

from domain.errors import LocalizedError
from infrastructure.persistence.database_connection import DatabaseConnection

logger = logging.getLogger(__name__)


# Predefined game types available for ALL categories
# Each game mode is available for every category, using the category as vocabulary source
GAME_TYPES = [
    {
        'i18n_key': 'game_reading',
        # Material Design Icons glyph shown on the game selection tile
        'icon': 0xF14F7,  # book-open-variant
        'route_screen': 'reading_library_screen',
        'icon_path': 'assets/images/game/reading.png',
        'display_order': 0
    },
    {
        'i18n_key': 'game_checking',
        # Material Design Icons glyph shown on the game selection tile
        'icon': 0xF0639,  # cards-outline
        'route_screen': 'checking_screen',
        'icon_path': 'assets/images/game/checking.png',
        'display_order': 1
    },
    {
        'i18n_key': 'game_writing',
        # Material Design Icons glyph shown on the game selection tile
        'icon': 0xF03EB,  # pencil
        'route_screen': 'writing_screen',
        'icon_path': 'assets/images/game/writing.png',
        'display_order': 2
    },
    {
        'i18n_key': 'game_listening',
        # Material Design Icons glyph shown on the game selection tile
        'icon': 0xF02CB,  # headphones
        'route_screen': 'listening_screen',
        'icon_path': 'assets/images/game/listening.png',
        'display_order': 3
    },
    {
        'i18n_key': 'game_speaking',
        # Material Design Icons glyph shown on the game selection tile
        'icon': 0xF036C,  # microphone
        'route_screen': 'speaking_screen',
        'icon_path': 'assets/images/game/speaking.png',
        'display_order': 4
    }
]


class SQLiteConfigRepository:
    """
    Repository for static application configuration.
    Handles languages, language pairs, and game configurations.
    """

    def __init__(self, db_connection: DatabaseConnection):
        self._db = db_connection

    def get_app_setting(self, key: str, default: str = '') -> str:
        """Get app-level setting from db_metadata table."""
        row = self._db.fetchone(
            "SELECT value FROM db_metadata WHERE key = ?",
            (key,)
        )
        if not row:
            return default
        return row['value']

    def set_app_setting(self, key: str, value: str) -> None:
        """Set app-level setting in db_metadata table."""
        self._db.execute(
            """INSERT OR REPLACE INTO db_metadata (key, value, updated_at)
               VALUES (?, ?, CURRENT_TIMESTAMP)""",
            (key, value)
        )
        self._db.get_connection().commit()

    # ===== Language Management =====

    def get_all_languages(self) -> list[dict]:
        """
        Get all available languages.

        Returns:
            List of language dictionaries
        """
        rows = self._db.fetchall(
            """SELECT locale, name, logo_path
               FROM languages
               WHERE is_active = 1
               ORDER BY locale"""
        )

        return [
            {
                'locale': row['locale'],
                'text': row['name'],
                'logo': row['logo_path'] or ''
            }
            for row in rows
        ]

    def add_language(self, locale: str, name: str, logo_path: str, display_order: int = 0) -> None:
        """
        Add a new language.

        Args:
            locale: Language locale code (e.g., 'EN', 'PL')
            name: Display name
            logo_path: Path to language logo image
            display_order: Sort order for display
        """
        try:
            self._db.execute(
                """INSERT OR REPLACE INTO languages
                   (locale, name, logo_path, display_order, is_active)
                   VALUES (?, ?, ?, ?, 1)""",
                (locale, name, logo_path, display_order)
            )
            self._db.get_connection().commit()
        except Exception as e:
            logger.error(f"Failed adding language: {e}")

    # ===== Language Pair Management =====

    def get_all_language_pairs(self) -> list[dict]:
        """
        Get all available language pairs.

        Returns:
            List of language pair dictionaries
        """
        rows = self._db.fetchall(
            """SELECT id, locale_from, locale_to, name, logo_path
               FROM language_pairs
               ORDER BY name"""
        )

        return [
            {
                'locale_from': row['locale_from'],
                'locale_to': row['locale_to'],
                'text': row['name'],
                'logo': row['logo_path'] or '',
                'source': f"assets/data/{row['locale_to']}/{row['locale_from']}/source.json",
                'store_path': '',
                'route_path': '',
                'category_id': '',  # Empty for language pairs
                'category_name': ''  # Empty for language pairs
            }
            for row in rows
        ]

    def get_language_pair(self, locale_from: str, locale_to: str) -> dict | None:
        """
        Get a specific language pair.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale

        Returns:
            Language pair dictionary or None
        """
        row = self._db.fetchone(
            """SELECT id, locale_from, locale_to, name, logo_path
               FROM language_pairs
               WHERE locale_from = ? AND locale_to = ?""",
            (locale_from, locale_to)
        )

        if not row:
            return None

        return {
            'locale_from': row['locale_from'],
            'locale_to': row['locale_to'],
            'text': row['name'],
            'logo': row['logo_path'] or '',
            'source': f"assets/data/{row['locale_to']}/{row['locale_from']}/source.json"
        }

    def add_language_pair(
        self,
        locale_from: str,
        locale_to: str,
        name: str,
        logo_path: str | None = None
    ) -> int:
        """
        Add a new language pair.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale
            name: Display name (e.g., "EN-PL (English - Polish)")
            logo_path: Optional path to logo image

        Returns:
            Language pair ID
        """
        normalized_from = locale_from.strip().upper()
        normalized_to = locale_to.strip().upper()

        existing = self.get_language_pair(normalized_from, normalized_to)
        if existing is not None:
            raise LocalizedError('error_language_pair_exists', pair=f"{normalized_from}-{normalized_to}")

        try:
            cursor = self._db.execute(
                """INSERT INTO language_pairs
                   (locale_from, locale_to, name, logo_path)
                   VALUES (?, ?, ?, ?)""",
                (normalized_from, normalized_to, name, logo_path)
            )
            self._db.get_connection().commit()
            return cursor.lastrowid
        except Exception as e:
            logger.error(f"Failed adding language pair: {e}")
            raise

    def delete_language_pair(self, locale_from: str, locale_to: str) -> int:
        """
        Delete a language pair.

        Cascading cleanup is handled by foreign keys:
        - game_categories.language_pair_id -> language_pairs.id (ON DELETE CASCADE)
        - vocabulary_items.language_pair_id -> language_pairs.id (ON DELETE CASCADE)

        Args:
            locale_from: Source language locale
            locale_to: Target language locale

        Returns:
            Number of deleted language pair rows
        """
        try:
            cursor = self._db.execute(
                """DELETE FROM language_pairs
                   WHERE locale_from = ? AND locale_to = ?""",
                (locale_from, locale_to)
            )
            self._db.get_connection().commit()
            return cursor.rowcount
        except Exception as e:
            logger.error(f"Failed deleting language pair: {e}")
            raise

    # ===== Game Configuration Management =====

    def get_dictionaries_for_language_pair(self, locale_from: str, locale_to: str) -> list[dict]:
        """
        Get all dictionaries/categories for a language pair.
        This is the second navigation level (after selecting a language pair).

        Args:
            locale_from: Source language locale
            locale_to: Target language locale

        Returns:
            List of dictionary/category dictionaries
        """
        query = """
            SELECT gc.id, gc.category_name, gc.vocabulary_source, gc.icon_path, gc.display_order
            FROM game_categories gc
            JOIN language_pairs lp ON gc.language_pair_id = lp.id
            WHERE lp.locale_from = ? AND lp.locale_to = ? AND gc.is_active = 1
            ORDER BY gc.display_order, gc.category_name
        """

        rows = self._db.fetchall(query, (locale_from, locale_to))

        return [
            {
                'id': row['id'],
                'text': row['category_name'],
                'logo': row['icon_path'] or '',
                'source': f"category_{row['id']}",  # Used for navigation
                'store_path': '',
                'route_path': '',
                'locale_from': locale_from,
                'locale_to': locale_to,
                'category_id': str(row['id']),  # For Add button
                'category_name': row['category_name'],  # For pre-filling form
                'vocabulary_source': row['vocabulary_source']  # For vocabulary loading
            }
            for row in rows
        ]

    def get_games_for_category(self, category_id: int) -> list[dict]:
        """
        Get all game modes for a specific dictionary/category.
        This is the third navigation level (after selecting a dictionary).

        Returns predefined games from GAME_TYPES, using the category's vocabulary_source.

        Args:
            category_id: Category ID

        Returns:
            List of game configuration dictionaries with i18n keys for names
        """
        # Get category's vocabulary source
        row = self._db.fetchone(
            "SELECT vocabulary_source FROM game_categories WHERE id = ?",
            (category_id,)
        )

        if not row:
            return []

        vocabulary_source = row['vocabulary_source']

        # Return predefined games with category's vocabulary source
        return [
            {
                'text': game['i18n_key'],  # i18n key for localization (e.g., 'game_checking')
                'description': '',
                'source': vocabulary_source,  # Category's vocabulary source
                'logo': game['icon_path'],
                'icon': game['icon'],
                'store_path': vocabulary_source,  # For vocabulary loading
                'route_path': game['route_screen'],  # Screen to navigate to
                'vocab_filter': vocabulary_source,
                'category_id': '',  # Empty for games
                'category_name': ''  # Empty for games
            }
            for game in sorted(GAME_TYPES, key=lambda x: x['display_order'])
        ]

    def get_games_for_language_pair(self, locale_from: str, locale_to: str) -> list[dict]:
        """
        Get all games for a language pair across all categories.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale

        Returns:
            List of game configuration dictionaries
        """
        query = """
            SELECT gc.id, gc.category_name, gc.vocabulary_source
            FROM game_categories gc
            JOIN language_pairs lp ON gc.language_pair_id = lp.id
            WHERE lp.locale_from = ? AND lp.locale_to = ? AND gc.is_active = 1
            ORDER BY gc.display_order
        """

        rows = self._db.fetchall(query, (locale_from, locale_to))

        # Generate all games for all categories
        result = []
        for cat in rows:
            for game in GAME_TYPES:
                result.append({
                    'name': game['i18n_key'],
                    'description': '',
                    'source': cat['vocabulary_source'],
                    'icon': game['icon_path'],
                    'route_screen': game['route_screen'],
                    'category': cat['category_name']
                })

        return result

    def add_game_category(
        self,
        locale_from: str,
        locale_to: str,
        category_name: str,
        vocabulary_source: str,
    ) -> int:
        """
        Add a game category for a language pair.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale
            category_name: Category name (display name)
            vocabulary_source: Vocabulary category to load (e.g., 'verbs', 'dictionary')

        Returns:
            Category ID
        """
        normalized_category_name = category_name.strip()

        if not normalized_category_name:
            raise LocalizedError('error_category_name_required')

        # Get language pair ID
        row = self._db.fetchone(
            "SELECT id FROM language_pairs WHERE locale_from = ? AND locale_to = ?",
            (locale_from, locale_to)
        )

        if not row:
            raise LocalizedError('error_language_pair_not_found', pair=f"{locale_from}-{locale_to}")

        language_pair_id = row['id']

        duplicate = self._db.fetchone(
            """SELECT id FROM game_categories
               WHERE language_pair_id = ?
                 AND lower(trim(category_name)) = lower(?)""",
            (language_pair_id, normalized_category_name)
        )

        if duplicate:
            raise LocalizedError('error_category_exists', name=normalized_category_name)

        try:
            cursor = self._db.execute(
                """INSERT INTO game_categories
                   (language_pair_id, category_name, vocabulary_source)
                   VALUES (?, ?, ?)""",
                (language_pair_id, normalized_category_name, vocabulary_source)
            )
            self._db.get_connection().commit()
            return cursor.lastrowid
        except Exception as e:
            logger.error(f"Failed adding game category: {e}")
            raise

    def delete_game_category(
        self,
        locale_from: str,
        locale_to: str,
        category_name: str,
    ) -> int:
        """
        Delete a game category for a language pair by category name.

        Args:
            locale_from: Source language locale
            locale_to: Target language locale
            category_name: Category name to delete

        Returns:
            Number of deleted category rows
        """
        row = self._db.fetchone(
            "SELECT id FROM language_pairs WHERE locale_from = ? AND locale_to = ?",
            (locale_from, locale_to)
        )

        if not row:
            raise LocalizedError('error_language_pair_not_found', pair=f"{locale_from}-{locale_to}")

        language_pair_id = row['id']

        try:
            with self._db.transaction() as conn:
                category_row = conn.execute(
                    """SELECT vocabulary_source
                       FROM game_categories
                       WHERE language_pair_id = ? AND category_name = ?""",
                    (language_pair_id, category_name)
                ).fetchone()

                if not category_row:
                    return 0

                vocabulary_source = category_row['vocabulary_source']

                conn.execute(
                    """DELETE FROM vocabulary_items
                       WHERE language_pair_id = ? AND category = ?""",
                    (language_pair_id, vocabulary_source)
                )

                cursor = conn.execute(
                    """DELETE FROM game_categories
                       WHERE language_pair_id = ? AND category_name = ?""",
                    (language_pair_id, category_name)
                )

                return cursor.rowcount
        except Exception as e:
            logger.error(f"Failed deleting game category: {e}")
            raise
