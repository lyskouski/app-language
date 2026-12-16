# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging

from kivy.app import App
from kivy.clock import Clock
from kivy.factory import Factory
from kivy.graphics import Color, Rectangle
from kivy.properties import (
    BooleanProperty,
    ListProperty,
    NumericProperty,
    ObjectProperty,
    StringProperty,
)
from kivy.uix.behaviors import ButtonBehavior, FocusBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.checkbox import CheckBox
from kivy.uix.recycleboxlayout import RecycleBoxLayout
from kivy.uix.screenmanager import Screen

from domain.entities.vocabulary_item import VocabularyItem

from .delete_confirmation_popup import show_delete_confirmation
from .dictionary_selection import build_selected_items

logger = logging.getLogger(__name__)


class SelectableRecycleBoxLayout(FocusBehavior, RecycleBoxLayout):
    """RecycleBoxLayout with selection support."""
    pass


# Register with Factory so KV can find it
Factory.register('SelectableRecycleBoxLayout', cls=SelectableRecycleBoxLayout)


class SelectionCheckBox(CheckBox):
    """Display-only checkbox: taps go through to the row, which toggles the selection.

    A disabled CheckBox would swallow the taps on it (Kivy consumes touches over disabled widgets).
    """

    def on_touch_down(self, touch):
        return False

    def on_touch_move(self, touch):
        return False

    def on_touch_up(self, touch):
        return False


class VocabularyItemWidget(ButtonBehavior, BoxLayout):
    """Widget for displaying a vocabulary item in RecycleView. ButtonBehavior enables touch events."""
    origin = StringProperty('')
    translation = StringProperty('')
    item_id = StringProperty('')
    item_index = NumericProperty(0)
    management_widget = ObjectProperty(None, allownone=True)
    selected = BooleanProperty(False)  # Directly from data dict, not computed

    # Bind to selected property changes to redraw canvas
    def _redraw_background(self):
        """Redraw the background based on current selection state."""
        self.canvas.before.clear()
        with self.canvas.before:
            if self.selected:
                Color(0.2, 0.8, 0.2, 0.3)  # Light green
            else:
                Color(0.6, 0.6, 0.6, 0.2)  # Light grey
            Rectangle(pos=self.pos, size=self.size)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Bind to all relevant properties that affect the background
        self.bind(selected=lambda *args: self._redraw_background(),
                  pos=lambda *args: self._redraw_background(),
                  size=lambda *args: self._redraw_background())
        # Initial draw
        Clock.schedule_once(lambda dt: self._redraw_background(), 0)

    def on_release(self):
        """Handle widget click to toggle selection. Called by ButtonBehavior."""
        # Don't toggle if a child widget (like Delete button) was clicked
        if hasattr(self, '_button_clicked') and self._button_clicked:
            self._button_clicked = False
            return

        try:
            if self.management_widget:
                self.management_widget.toggle_item_selection(self.item_id)
        except Exception as e:
            logger.error(f"VocabularyItemWidget.on_release failed: {e}")


class DictionaryManagementScreen(Screen):
    """Screen for managing vocabulary items in the current study set."""

    def on_enter(self):
        """Reload data when screen becomes visible."""
        if hasattr(self, 'ids') and 'management_widget' in self.ids:
            widget = self.ids.management_widget
            if widget.keep_state_on_enter:
                # Back from editing an item: the list is already updated, keep the selection in progress
                widget.keep_state_on_enter = False
                Clock.schedule_once(lambda dt: widget.populate_rv(), 0)
                return
            widget.load_vocabulary_items()
            Clock.schedule_once(lambda dt: widget.populate_rv(), 0.1)


class DictionaryManagementWidget(BoxLayout):
    data = ListProperty([])  # Display rows, one per item of `_items` (same order)
    selected_indices = ListProperty([])  # Track selected indices, not item_ids
    keep_state_on_enter = BooleanProperty(False)  # Skip the reload once (returning from the edit screen)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Loaded vocabulary: kept whole so a selection passes sound/image on to the practices
        self._items: list[VocabularyItem] = []

    def _get_app(self):
        return App.get_running_app()

    def _get_main_screen(self):
        app = self._get_app()
        if not app or not hasattr(app, 'root') or not app.root:
            return None

        if 'main_screen' not in app.root.screen_names:
            return None

        return app.root.get_screen('main_screen')

    def _get_category_id(self):
        main_screen = self._get_main_screen()
        if not main_screen or not hasattr(main_screen, 'ids') or 'root_widget' not in main_screen.ids:
            return None

        path = main_screen.ids.root_widget.path
        if not path or not path.startswith('category_'):
            return None

        try:
            return int(path.split('_')[1])
        except (IndexError, ValueError):
            return None

    def _get_vocabulary_source(self, category_id):
        app = self._get_app()
        config_repo = app.container.config_repository()
        games = config_repo.get_games_for_category(category_id)

        if not games:
            return None

        return games[0].get('source', '')

    def _build_data_rows(self, all_vocab: list[VocabularyItem]):
        return [
            {
                'origin': item.origin,
                'translation': item.translation,
                'category': item.category,
                'item_id': str(idx),
                'item_index': idx,
            }
            for idx, item in enumerate(all_vocab)
        ]

    def _selected_origin_set(self):
        app = self._get_app()
        if not app or not app.store:
            return set()

        return {
            item.origin
            for item in app.store
            if hasattr(item, 'origin')
        }

    def _sync_selection_from_store(self):
        store_origins = self._selected_origin_set()
        self.selected_indices = [
            idx for idx, item in enumerate(self.data)
            if item.get('origin', '') in store_origins
        ]

    def _build_recycleview_data(self):
        return [
            {
                'origin': item['origin'],
                'translation': item['translation'],
                'category': item.get('category'),
                'item_id': str(idx),
                'item_index': idx,
                'selected': idx in self.selected_indices,
                'management_widget': self,
            }
            for idx, item in enumerate(self.data)
        ]

    def _shift_selected_indices_after_delete(self, deleted_index):
        updated_selected = []
        for idx in self.selected_indices:
            if idx == deleted_index:
                continue
            if idx > deleted_index:
                updated_selected.append(idx - 1)
            else:
                updated_selected.append(idx)
        return updated_selected

    def _remove_item_from_store(self, origin, translation, category):
        app = self._get_app()
        if not app or not hasattr(app, 'store'):
            return

        app.store = [
            item for item in app.store
            if not (
                getattr(item, 'origin', None) == origin and
                getattr(item, 'translation', None) == translation and
                getattr(item, 'category', None) == category
            )
        ]

    def _build_selected_items(self) -> list[VocabularyItem]:
        return build_selected_items(self._items, self.selected_indices)

    def load_vocabulary_items(self):
        """Load vocabulary items for the currently selected category."""
        try:
            self._items = []
            self.data = []
            self.selected_indices = []

            category_id = self._get_category_id()
            if category_id is None:
                return

            app = self._get_app()
            vocabulary_source = self._get_vocabulary_source(category_id)
            if not vocabulary_source:
                return

            vocab_repo = app.container.vocabulary_repository()
            self._items = vocab_repo.load_by_language_pair(app.locale_from, app.locale_to, vocabulary_source)

            self.data = self._build_data_rows(self._items)
            self._sync_selection_from_store()

            logger.debug(f"Loaded {len(self.data)} items, {len(self.selected_indices)} selected")
        except Exception as e:
            logger.exception(f"load_vocabulary_items failed: {e}")

    def populate_rv(self):
        """Populate the RecycleView with vocabulary item data."""
        if not hasattr(self, 'ids') or 'item_view' not in self.ids:
            Clock.schedule_once(lambda dt: self.populate_rv(), 0.2)
            return

        try:
            self.ids.item_view.data = self._build_recycleview_data()
        except Exception as e:
            logger.exception(f"populate_rv failed: {e}")

    def toggle_item_selection(self, item_id):
        """Toggle selection of a vocabulary item by ID."""
        try:
            item_index = int(item_id)
            if item_index in self.selected_indices:
                self.selected_indices = [idx for idx in self.selected_indices if idx != item_index]
            else:
                self.selected_indices = list(self.selected_indices) + [item_index]

            self.populate_rv()
        except Exception as e:
            logger.exception(f"toggle_item_selection failed: {e}")

    def delete_item(self, item_id):
        """Delete a vocabulary item from database and refresh list."""
        try:
            item_index = int(item_id)
            if item_index < 0 or item_index >= len(self._items):
                return

            item = self._items[item_index]
            app = self._get_app()
            app.container.vocabulary_repository().delete_vocabulary_item(
                app.locale_from,
                app.locale_to,
                item.origin,
                translation=item.translation,
                category=item.category,
            )

            del self._items[item_index]
            del self.data[item_index]
            self.selected_indices = self._shift_selected_indices_after_delete(item_index)
            self._remove_item_from_store(item.origin, item.translation, item.category)

            self.populate_rv()
        except Exception as e:
            logger.exception(f"delete_item failed: {e}")

    def _replace_item_in_store(self, old_item: VocabularyItem, new_item: VocabularyItem):
        app = self._get_app()
        if not app or not getattr(app, 'store', None):
            return

        app.store = [
            new_item if (
                getattr(item, 'origin', None) == old_item.origin and
                getattr(item, 'translation', None) == old_item.translation and
                getattr(item, 'category', None) == old_item.category
            ) else item
            for item in app.store
        ]

    def _on_item_edited(self, item_index, old_item: VocabularyItem, new_item: VocabularyItem):
        """Update the list and the study set in place after the edit screen saved the item."""
        if 0 <= item_index < len(self._items) and self._items[item_index] == old_item:
            self._items[item_index] = new_item
            self.data[item_index] = self._build_data_rows([new_item])[0] | {
                'item_id': str(item_index),
                'item_index': item_index,
            }
        self._replace_item_in_store(old_item, new_item)

    def edit_item(self, item_id):
        """Open the vocabulary form pre-filled with the item to edit it."""
        try:
            item_index = int(item_id)
            if item_index < 0 or item_index >= len(self._items):
                return

            app = self._get_app()
            if 'vocabulary_add_screen' not in app.root.screen_names:
                return

            edit_screen = app.root.get_screen('vocabulary_add_screen')
            edit_screen.open_for_edit(
                self._items[item_index],
                return_screen='dictionary_management_screen',
                on_saved=lambda old, new: self._on_item_edited(item_index, old, new),
            )
            # Saved or cancelled, the list stays current: keep the selection in progress on return
            self.keep_state_on_enter = True
            app.next_screen('vocabulary_add_screen')
        except Exception as e:
            logger.exception(f"edit_item failed: {e}")

    def confirm_delete_item(self, item_id):
        item_id = str(item_id)
        show_delete_confirmation(lambda: self.delete_item(item_id))

    def apply_selection(self):
        """Apply the selected items to the app store."""
        try:
            app = App.get_running_app()
            selected_items = self._build_selected_items()

            app.set_study_items(selected_items)
            app.custom_selection_active = True
            self.go_back()
        except Exception as e:
            logger.exception(f"apply_selection failed: {e}")

    def go_back(self):
        """Navigate back to previous screen."""
        app = App.get_running_app()
        app.next_screen('main_screen')
