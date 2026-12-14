# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""
Database connection and management module.
Provides SQLite database connection with proper resource management.
"""

import logging
import os
import sqlite3
import threading
from contextlib import contextmanager

from infrastructure.persistence.database_patches import DatabasePatches

logger = logging.getLogger(__name__)


def _find_schema_file() -> str | None:
    """Find the database schema file, handling both desktop and Android."""
    # First try relative to this file (desktop)
    local_path = os.path.join(os.path.dirname(__file__), 'database_schema.sql')
    if os.path.exists(local_path):
        return local_path

    # Try Kivy resource system (Android and packaged apps)
    try:
        from kivy.resources import resource_find
        # Direct filename
        schema_path = resource_find('database_schema.sql')
        if schema_path:
            return schema_path
        # Try with infrastructure path prefix
        schema_path = resource_find('infrastructure/persistence/database_schema.sql')
        if schema_path:
            return schema_path
        # Try src path prefix
        schema_path = resource_find('src/infrastructure/persistence/database_schema.sql')
        if schema_path:
            return schema_path
    except ImportError:
        pass

    # Android fallback: try common app directories
    try:
        # On Android, try to find in app's files directory
        from kivy.app import App

        from android import mActivity  # noqa: F401
        app = App.get_running_app()
        if app:
            android_paths = [
                os.path.join(app.user_data_dir, '..', 'app', 'src', 'infrastructure', 'persistence', 'database_schema.sql'),
                os.path.join(app.user_data_dir, '..', 'app', 'infrastructure', 'persistence', 'database_schema.sql'),
            ]
            for path in android_paths:
                normalized = os.path.normpath(path)
                if os.path.exists(normalized):
                    return normalized
    except ImportError:
        pass

    return None


class DatabaseConnection:
    """
    Singleton database connection manager.
    Ensures single connection per thread and proper resource cleanup.
    """

    _instance = None
    _lock = threading.Lock()

    @staticmethod
    def _normalize_path(path: str) -> str:
        """Normalize path for consistent comparison."""
        return os.path.normpath(os.path.abspath(path))

    def __new__(cls, db_path: str):
        normalized_path = cls._normalize_path(db_path)

        with cls._lock:
            # If instance exists but with different path, reset it
            if cls._instance is not None:
                existing_path = getattr(cls._instance, 'db_path', None)
                if existing_path and cls._normalize_path(existing_path) != normalized_path:
                    logger.info(f"DatabaseConnection: switching from {existing_path} to {normalized_path}")
                    cls._instance.close()
                    cls._instance._initialized = False
                    cls._instance = None

            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
                cls._instance.db_path = normalized_path
        return cls._instance

    def __init__(self, db_path: str):
        normalized_path = self._normalize_path(db_path)

        if getattr(self, '_initialized', False) and self.db_path == normalized_path:
            return

        self.db_path = normalized_path
        self._local = threading.local()
        self._initialized = True
        # Ensure database directory exists
        db_dir = os.path.dirname(normalized_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        # Initialize database schema
        self._init_database()

    def _init_database(self) -> None:
        """Initialize database schema if not exists."""
        schema_path = _find_schema_file()

        with self.get_connection() as conn:
            if schema_path:
                with open(schema_path, encoding='utf-8') as f:
                    schema_sql = f.read()
                    conn.executescript(schema_sql)
            else:
                logger.warning("Database schema file not found")

        # Apply patches for existing installations
        self._load_patches()

        with self.get_connection() as conn:
            DatabasePatches.apply_all(conn)

    def _load_patches(self) -> None:
        """Dynamically load all patch modules from the patches folder."""
        import importlib.util
        from pathlib import Path

        # Find patches directory
        patches_dir = Path(__file__).parent.parent.parent / 'patches'

        if not patches_dir.exists():
            # Always shipped with the application: missing means a packaging error (e.g. PyInstaller datas)
            logger.warning(f"Database patches folder not found: {patches_dir}")
            return

        # Get all .py files in patches directory (excluding __init__.py)
        patch_files = sorted([
            f for f in patches_dir.glob('*.py')
            if f.stem != '__init__' and not f.stem.startswith('_')
        ])

        # Load each patch file by absolute path, so numeric file names are supported.
        for patch_file in patch_files:
            try:
                module_name = f'patches_runtime_{patch_file.stem}'
                spec = importlib.util.spec_from_file_location(module_name, str(patch_file))
                if not spec or not spec.loader:
                    raise ImportError(f"Unable to create import spec for {patch_file.name}")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            except Exception as e:
                logger.warning(f"Failed to load patch '{patch_file.name}': {e}")

    def get_connection(self) -> sqlite3.Connection:
        """
        Get thread-local database connection.

        Returns:
            SQLite connection with row factory enabled
        """
        if not hasattr(self._local, 'connection'):
            self._local.connection = sqlite3.connect(
                self.db_path,
                check_same_thread=False,
                timeout=10.0
            )
            self._local.connection.row_factory = sqlite3.Row
            # Enable foreign keys
            self._local.connection.execute("PRAGMA foreign_keys = ON")
            # Enable WAL mode for better concurrency
            self._local.connection.execute("PRAGMA journal_mode = WAL")

        return self._local.connection

    @contextmanager
    def transaction(self):
        """
        Context manager for database transactions.

        Usage:
            with db.transaction() as conn:
                conn.execute("INSERT ...")
        """
        conn = self.get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def execute(self, query: str, params=None) -> sqlite3.Cursor:
        """
        Execute a single query.

        Args:
            query: SQL query string
            params: Query parameters (tuple or dict)

        Returns:
            Cursor with results
        """
        conn = self.get_connection()
        if params:
            return conn.execute(query, params)
        return conn.execute(query)

    def fetchone(self, query: str, params=None) -> sqlite3.Row | None:
        """
        Fetch single row.

        Args:
            query: SQL query string
            params: Query parameters

        Returns:
            Single row or None
        """
        cursor = self.execute(query, params)
        return cursor.fetchone()

    def fetchall(self, query: str, params=None) -> list:
        """
        Fetch all rows.

        Args:
            query: SQL query string
            params: Query parameters

        Returns:
            List of rows
        """
        cursor = self.execute(query, params)
        return cursor.fetchall()

    def close(self) -> None:
        """Close database connection."""
        if hasattr(self._local, 'connection'):
            self._local.connection.close()
            delattr(self._local, 'connection')

    def __del__(self):
        """Cleanup on deletion."""
        self.close()


def get_database(db_path: str | None = None) -> DatabaseConnection:
    """
    Factory function to get database instance.

    Args:
        db_path: Path to SQLite database file. If None, uses default.

    Returns:
        DatabaseConnection instance
    """
    if db_path is None:
        from kivy.app import App
        app = App.get_running_app()
        if app:
            db_path = os.path.join(app.user_data_dir, 'tlum.db')
        else:
            db_path = 'tlum.db'

    return DatabaseConnection(db_path)
