# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging
import os
import threading
import time

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.metrics import dp, sp
from kivy.properties import (
    BooleanProperty,
    ListProperty,
    NumericProperty,
    StringProperty,
)
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen

from domain.errors import LocalizedError

from .delete_confirmation_popup import show_delete_confirmation
from .language_pair_io_screen import choose_file

logger = logging.getLogger(__name__)


class ReadingLibraryScreen(Screen):
    """
    "Reading" game, first level: import documents (.txt, other formats via parser registry)
    into the current category and pick one of the imported texts to read.
    """
    category_id = StringProperty('')
    vocabulary_source = StringProperty('')
    title_text = StringProperty('')
    description_text = StringProperty('')
    file_path = StringProperty('')
    status_text = StringProperty('')
    is_busy = BooleanProperty(False)
    # Shown instead of the form while a document is imported
    busy_file_name = StringProperty('')
    busy_elapsed = StringProperty('0:00')
    busy_progress = NumericProperty(0)  # 0.0 - 1.0, indeterminate sweep
    texts = ListProperty([])

    _BUSY_SWEEP_SECONDS = 1.6

    def _service(self):
        return App.get_running_app().container.reading_service()

    def open_for_category(self, category_id, vocabulary_source):
        """Called by the main screen before navigation: scope the screen to a category."""
        self.category_id = str(category_id or '')
        self.vocabulary_source = vocabulary_source or ''
        self.status_text = ''

    def on_kv_post(self, base_widget):
        # Wrapped titles change their height with the list width (rotation, window resize)
        self._resize_trigger = Clock.create_trigger(lambda dt: self._update_card_heights(), 0.1)
        self.ids.texts_view.bind(width=lambda *_: self._resize_trigger())
        # Only one of form / progress panel is in the layout (a hidden widget would still take touches).
        # `ids` are weak references: keep the panel that is out of the tree alive
        self._import_form = self.ids.import_form.__self__
        self._import_progress = self.ids.import_progress.__self__
        self._show_panel(self._import_form, self._import_progress)

    @staticmethod
    def _show_panel(shown, hidden):
        parent = hidden.parent or shown.parent
        if hidden.parent is not None:
            index = parent.children.index(hidden)
            parent.remove_widget(hidden)
            if shown.parent is None:
                parent.add_widget(shown, index=index)

    def on_enter(self):
        self.load_texts()

    def load_texts(self):
        if not self.category_id:
            self.texts = []
            return
        try:
            items = self._service().list_texts(int(self.category_id))
        except Exception as e:
            logger.error(f"Failed loading reading texts: {e}")
            items = []
        self.texts = [
            {
                'row_index': index,
                'text_id': str(item.id),
                'title': item.title,
                'description': item.description,
                'format_label': item.format.upper(),
                'source_name': item.source_name,
                'progress': item.completeness,
            }
            for index, item in enumerate(items)
        ]
        self._update_card_heights()

    def _update_card_heights(self):
        width = self.ids.texts_view.width if 'texts_view' in self.ids else 0
        texts = [dict(text, height=self.card_height(text['title'], width)) for text in self.texts]
        if [t['height'] for t in texts] != [t.get('height') for t in self.texts]:
            self.texts = texts

    @staticmethod
    def card_height(title: str, list_width: float) -> float:
        """Card height for a title wrapped in the text column of a card (see reading_library_screen.kv)."""
        # list padding 2*12, card padding 2*12, badge 52, delete button 40, spacing 2*8
        text_width = max(dp(80), list_width - dp(24 + 24 + 52 + 40 + 16))
        label = CoreLabel(
            text=title, font_size=sp(16), bold=True, text_size=(text_width, None),
            font_name=App.get_running_app().font_for_text(title),
        )
        label.refresh()
        title_height = label.texture.height if label.texture else sp(20)
        # description line, progress row (18), spacing (2*2) and card padding (2*8)
        rest = sp(13) * 1.25 + dp(18) + dp(4) + dp(16)
        return max(dp(96), title_height + rest)

    def file_hint(self):
        return ' · '.join(self._service().format_names())

    def browse(self):
        choose_file(self, self._service().file_patterns())

    def on_is_busy(self, _instance, busy):
        if busy:
            self._show_panel(self._import_progress, self._import_form)
        else:
            self._show_panel(self._import_form, self._import_progress)
        if busy:
            self._busy_started = time.monotonic()
            self.busy_progress = 0
            self.busy_elapsed = '0:00'
            self._busy_event = Clock.schedule_interval(self._update_busy, 1 / 30)
        elif getattr(self, '_busy_event', None) is not None:
            self._busy_event.cancel()
            self._busy_event = None

    def _update_busy(self, _dt):
        elapsed = time.monotonic() - self._busy_started
        # Parsers report no progress: a repeating sweep shows the import is alive
        self.busy_progress = (elapsed % self._BUSY_SWEEP_SECONDS) / self._BUSY_SWEEP_SECONDS
        seconds = int(elapsed)
        self.busy_elapsed = f'{seconds // 60}:{seconds % 60:02d}'

    def import_text(self):
        if self.is_busy:
            return
        self.busy_file_name = os.path.basename(self.file_path.strip())
        self.is_busy = True
        self.status_text = ''
        # Large documents (e.g. PDF books) take seconds to parse: keep the UI responsive
        args = (self.category_id, self.file_path, self.title_text, self.description_text)
        threading.Thread(target=self._run_import, args=args, daemon=True).start()

    def _run_import(self, category_id, file_path, title, description):
        try:
            if not category_id:
                raise LocalizedError('error_category_not_selected')
            self._service().import_document(int(category_id), file_path, title, description)
            error = None
        except Exception as e:
            error = e
        Clock.schedule_once(lambda dt: self._on_import_finished(error), 0)

    def _on_import_finished(self, error):
        app = App.get_running_app()
        self.is_busy = False
        if error is not None:
            self.status_text = app.error_text(error)
            return
        self.title_text = ''
        self.description_text = ''
        self.file_path = ''
        self.status_text = app._('reading_imported', app.locale)
        self.load_texts()

    def open_text(self, text_id):
        app = App.get_running_app()
        reader = app.root.get_screen('reader_screen')
        reader.open_text(int(text_id), self.vocabulary_source)
        app.next_screen('reader_screen')

    def confirm_delete(self, text_id):
        show_delete_confirmation(lambda: self._delete(text_id))

    def _delete(self, text_id):
        try:
            self._service().delete_text(int(text_id))
        except Exception as e:
            self.status_text = App.get_running_app().error_text(e)
        self.load_texts()

    def go_back(self):
        App.get_running_app().next_screen('game_selection_screen')


class ReadingTextCard(ButtonBehavior, BoxLayout):
    """Card of an imported text: title, description and source format."""
    row_index = NumericProperty(-1)
    text_id = StringProperty('')
    title = StringProperty('')
    description = StringProperty('')
    format_label = StringProperty('')
    source_name = StringProperty('')
    progress = NumericProperty(0)  # 0.0 - 1.0
