# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging

from kivy.app import App
from kivy.properties import ListProperty, StringProperty
from kivy.uix.screenmanager import Screen

from domain.entities.vocabulary_item import VocabularyItem

logger = logging.getLogger(__name__)


class VocabularyAddScreen(Screen):
    """
    Screen for adding new vocabulary items to the database.
    Follows Clean Architecture principles with dependency injection.
    """
    origin_text = StringProperty('')
    translation_text = StringProperty('')
    sound_path_text = StringProperty('')
    image_path_text = StringProperty('')
    category_text = StringProperty('dictionary')
    category_id = StringProperty('')  # Category ID for database
    difficulty_text = StringProperty('0')
    status_text = StringProperty('')

    categories = ListProperty(['dictionary', 'verbs', 'numbers', 'articulation'])

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def _get_app(self):
        return App.get_running_app()

    def clear_form(self):
        """Clear all form fields except category (which is pre-filled)."""
        self.origin_text = ''
        self.translation_text = ''
        self.sound_path_text = ''
        self.image_path_text = ''
        self.difficulty_text = '0'
        self.status_text = ''
        # Don't clear category_text or category_id - they're pre-filled

    def save_vocabulary_item(self):
        """
        Save a new vocabulary item to the database.
        Uses dependency injection to get repository from container.
        """
        app = self._get_app()

        # Validate required fields
        if not self.origin_text or not self.translation_text:
            self.status_text = app._('error_origin_translation_required', app.locale)
            return

        if not app.locale_from or not app.locale_to:
            self.status_text = app._('error_language_pair_not_selected', app.locale)
            return

        try:
            # Get repository from DI container
            vocab_repo = app.container.vocabulary_repository()

            # Create vocabulary item entity
            new_item = VocabularyItem(
                origin=self.translation_text.strip(),
                translation=self.origin_text.strip(),
                sound=self.sound_path_text.strip() if self.sound_path_text else None,
                image=self.image_path_text.strip() if self.image_path_text else None,
                category=self.category_text.strip() if self.category_text else None
            )

            # Save to database
            vocab_repo.save_vocabulary_items(
                app.locale_from,
                app.locale_to,
                [new_item],
                replace=False  # Append, don't replace existing items
            )
            self.status_text = ''

            # Clear form and return to main screen
            self.clear_form()
            app.next_screen('main_screen')

        except ValueError as e:
            self.status_text = app.error_text(e)
            logger.info(f"Validation failed: {e}")
        except Exception as e:
            self.status_text = app._('error_vocabulary_add_failed', app.locale).format(details=app.error_text(e))
            logger.error(f"Failed adding vocabulary item: {e}")

    def cancel(self):
        """Cancel and return to main screen."""
        app = self._get_app()
        self.clear_form()
        app.next_screen('main_screen')
