# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from kivy.app import App
from kivy.clock import Clock
from kivy.properties import BooleanProperty, ListProperty, NumericProperty, StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen

from domain.errors import LocalizedError

from .delete_confirmation_popup import show_delete_confirmation
from .language_pair_io_screen import choose_file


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
    texts = ListProperty([])

    def _service(self):
        return App.get_running_app()._container.reading_service()

    def open_for_category(self, category_id, vocabulary_source):
        """Called by the main screen before navigation: scope the screen to a category."""
        self.category_id = str(category_id or '')
        self.vocabulary_source = vocabulary_source or ''
        self.status_text = ''

    def on_enter(self):
        self.load_texts()

    def load_texts(self):
        if not self.category_id:
            self.texts = []
            return
        try:
            items = self._service().list_texts(int(self.category_id))
        except Exception as e:
            print(f"ERROR loading reading texts: {e}")
            items = []
        self.texts = [
            {
                'row_index': index,
                'text_id': str(item.id),
                'title': item.title,
                'description': item.description,
                'format_label': item.format.upper(),
                'source_name': item.source_name,
            }
            for index, item in enumerate(items)
        ]

    def file_hint(self):
        return ', '.join(self._service().file_patterns())

    def browse(self):
        choose_file(self, self._service().file_patterns())

    def import_text(self):
        if self.is_busy:
            return
        self.is_busy = True
        self.status_text = ''
        Clock.schedule_once(lambda dt: self._run_import(), 0)

    def _run_import(self):
        app = App.get_running_app()
        try:
            if not self.category_id:
                raise LocalizedError('error_category_not_selected')
            self._service().import_document(
                int(self.category_id), self.file_path, self.title_text, self.description_text
            )
            self.title_text = ''
            self.description_text = ''
            self.file_path = ''
            self.status_text = app._('reading_imported', app.locale)
            self.load_texts()
        except Exception as e:
            self.status_text = app.error_text(e)
        finally:
            self.is_busy = False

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
        App.get_running_app().next_screen('main_screen')


class ReadingTextCard(ButtonBehavior, BoxLayout):
    """Card of an imported text: title, description and source format."""
    row_index = NumericProperty(-1)
    text_id = StringProperty('')
    title = StringProperty('')
    description = StringProperty('')
    format_label = StringProperty('')
    source_name = StringProperty('')
