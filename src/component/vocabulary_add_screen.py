# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging

from kivy.app import App
from kivy.properties import ListProperty, ObjectProperty, StringProperty
from kivy.uix.screenmanager import Screen

from domain.entities.vocabulary_item import VocabularyItem

logger = logging.getLogger(__name__)


class VocabularyAddScreen(Screen):
    """
    Screen for adding a new vocabulary item to the database, or editing an existing one.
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
    # Item being edited (edit mode), None when adding a new item
    edit_item = ObjectProperty(None, allownone=True)
    # Screen to open after save / cancel
    return_screen = StringProperty('main_screen')

    categories = ListProperty(['dictionary', 'verbs', 'numbers', 'articulation'])

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Called with (old_item, new_item) after an edited item is saved
        self._on_saved = None

    def _get_app(self):
        return App.get_running_app()

    def open_for_add(self, category_text, category_id, return_screen='main_screen'):
        """Prepare an empty form for adding a new item to the given category."""
        self.edit_item = None
        self._on_saved = None
        self.clear_form()
        self.category_text = category_text or ''
        self.category_id = str(category_id or '')
        self.return_screen = return_screen

    def open_for_edit(self, item: VocabularyItem, return_screen='main_screen', on_saved=None):
        """Prepare the form pre-filled with an existing item to edit it."""
        self.clear_form()
        self.edit_item = item
        self._on_saved = on_saved
        self.return_screen = return_screen
        # The form fields are swapped against the entity, the same way as on save
        self.origin_text = item.translation or ''
        self.translation_text = item.origin or ''
        self.sound_path_text = item.sound or ''
        self.image_path_text = item.image or ''
        self.category_text = item.category or ''
        self.category_id = ''

    def _close(self):
        app = self._get_app()
        target = self.return_screen or 'main_screen'
        self.clear_form()
        self.edit_item = None
        self._on_saved = None
        self.return_screen = 'main_screen'
        app.next_screen(target)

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
        Save the vocabulary item to the database: add a new one, or update the edited one.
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

            if self.edit_item is not None:
                old_item = self.edit_item
                vocab_repo.update_vocabulary_item(app.locale_from, app.locale_to, old_item, new_item)
                if self._on_saved:
                    self._on_saved(old_item, new_item)
            else:
                vocab_repo.save_vocabulary_items(
                    app.locale_from,
                    app.locale_to,
                    [new_item],
                    replace=False  # Append, don't replace existing items
                )
            self.status_text = ''

            # Clear form and return to the previous screen
            self._close()

        except ValueError as e:
            self.status_text = app.error_text(e)
            logger.info(f"Validation failed: {e}")
        except Exception as e:
            self.status_text = app._('error_vocabulary_add_failed', app.locale).format(details=app.error_text(e))
            logger.error(f"Failed adding vocabulary item: {e}")

    def cancel(self):
        """Cancel and return to the previous screen."""
        self._close()
