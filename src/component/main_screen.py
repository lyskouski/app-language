# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from kivy.app import App
from kivy.clock import Clock
from kivy.properties import ListProperty, OptionProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen

from .delete_confirmation_popup import show_delete_confirmation


class MainScreen(Screen):
    def on_enter(self):
        """Reload data when screen becomes visible."""
        # Access the root_widget by id and reload its data
        if hasattr(self, 'ids') and 'root_widget' in self.ids:
            root_widget = self.ids.root_widget
            if hasattr(root_widget, '_config_repo'):
                # Simply reload data with current path
                # Don't change navigation state - let breadcrumbs handle that
                root_widget.load_data()
                root_widget.populate_rv()

class RootWidget(BoxLayout):
    data = ListProperty([])
    filtered_data = ListProperty([])
    path = StringProperty('root')
    navigation_level = OptionProperty('main', options=('main', 'categories', 'games'))
    selected_category_id = StringProperty('')

    def __init__(self, **kwargs):
        super(RootWidget, self).__init__(**kwargs)
        self._filter_text = ''  # Store filter text as regular attribute
        # Defer initialization until app is fully ready
        Clock.schedule_once(lambda dt: self._init_widget(), 0.1)

    def _init_widget(self):
        """Initialize widget after app is ready."""
        try:
            # Get services from DI container
            app = App.get_running_app()
            if not app or not hasattr(app, '_container'):
                print("ERROR: App not ready or missing container!")
                return

            self._config_repo = app._container.config_repository()

            self.load_data()
            Clock.schedule_once(lambda dt: self.populate_rv(), 0.1)
        except Exception as e:
            print(f"ERROR in MainScreen._init_widget: {e}")
            import traceback
            traceback.print_exc()

    def load_breadcrumb(self, path):
        """Navigate back using breadcrumb."""
        breadcrumbs = self.ids.breadcrumb_view.data
        cut_index = None
        for i, crumb in enumerate(breadcrumbs):
            if crumb.get('source') == path:
                cut_index = i
                break
        if cut_index is not None:
            self.path = path
            self.navigation_level = breadcrumbs[cut_index].get('level', 'main')
            self.ids.breadcrumb_view.data = breadcrumbs[:cut_index]
        else:
            self.path = 'root'
            self.navigation_level = 'main'
            self.ids.breadcrumb_view.data = []

        self.selected_category_id = ''
        self.load_data()
        self.populate_rv()

    def go_back(self):
        """Navigate one level up: games → categories → main."""
        breadcrumbs = self.ids.breadcrumb_view.data
        if breadcrumbs:
            self.load_breadcrumb(breadcrumbs[-1].get('source'))

    def load_data(self):
        """Load data from SQLite database."""
        self.data = []
        self._filter_text = ''  # Reset filter when loading new data

        app = App.get_running_app()

        if self.navigation_level == 'main':
            self.data = self._config_repo.get_all_language_pairs()
        elif self.navigation_level == 'categories':
            if app.locale_from and app.locale_to:
                dictionaries = self._config_repo.get_dictionaries_for_language_pair(app.locale_from, app.locale_to)
                self.data = dictionaries
            else:
                print("ERROR: locale_from or locale_to not set!")
                self.data = []
        elif self.navigation_level == 'games' and self.selected_category_id:
            games = self._config_repo.get_games_for_category(int(self.selected_category_id))

            for game in games:
                game['locale_from'] = app.locale_from
                game['locale_to'] = app.locale_to

            if not app._custom_selection_active and games:
                vocabulary_source = games[0].get('source', '')
                if vocabulary_source:
                    app.init_store(vocabulary_source)
            self.data = games

        # Initialize filtered data when data is loaded
        self._update_filtered_data()

    def reload_data(self):
        """Reload the current view and refresh the RecycleView."""
        self.load_data()
        self.populate_rv()

    def _get_app(self):
        return App.get_running_app()

    def _get_screen(self, screen_name):
        app = self._get_app()
        if not app or not hasattr(app, 'root') or not app.root:
            return None

        if screen_name not in app.root.screen_names:
            return None

        return app.root.get_screen(screen_name)

    def _go_to_loading_then(self, screen_name):
        app = self._get_app()
        if not app:
            return

        app.next_screen('loading_screen')
        Clock.schedule_once(
            lambda dt: app.next_screen(screen_name, self._get_screen('loading_screen')),
            1
        )

    def update_data(self, info):
        """Handle navigation when a language pair, dictionary, or game is clicked."""
        try:
            app = self._get_app()

            # Update locale settings
            if (info.locale_from != ''):
                app.locale_from = info.locale_from
            if (info.locale_to != ''):
                app.locale_to = info.locale_to

            # Check if this is a game (has route_path) - Level 3 → Game screen
            if (info.route_path != ''):
                self.play_game(info)
                return

            next_level = {'main': 'categories', 'categories': 'games'}.get(self.navigation_level)
            if not next_level:
                return

            self.ids.breadcrumb_view.data.append({
                'text': info.text,
                'source': self.path,
                'level': self.navigation_level,
            })
            self.path = info.source
            self.navigation_level = next_level
            self.selected_category_id = info.category_id if next_level == 'games' else ''
            self.load_data()
            self.populate_rv()
        except Exception as e:
            print(f"ERROR in update_data: {e}")
            import traceback
            traceback.print_exc()

    def play_game(self, info):
        """Load vocabulary and navigate to a game screen."""
        try:
            # Category-scoped games (e.g. Reading) need no study set: open them directly
            target = self._get_screen(info.route_path)
            if target is not None and hasattr(target, 'open_for_category'):
                target.open_for_category(self.selected_category_id, info.source)
                self._get_app().next_screen(info.route_path)
                return

            self._go_to_loading_then(info.route_path)
        except Exception as e:
            print(f"ERROR in play_game: {e}")
            import traceback
            traceback.print_exc()

    def add_vocabulary(self, info):
        """Navigate to vocabulary add screen with category pre-filled."""
        try:
            app = self._get_app()

            # Get the vocabulary add screen and set category
            add_screen = self._get_screen('vocabulary_add_screen')
            if not add_screen:
                return

            add_screen.category_text = info.category_name
            add_screen.category_id = info.category_id

            # Navigate to add screen
            app.next_screen('vocabulary_add_screen')
        except Exception as e:
            print(f"ERROR in add_vocabulary: {e}")
            import traceback
            traceback.print_exc()

    def confirm_delete(self, info):
        category_name = info.category_name
        locale_from = info.locale_from
        locale_to = info.locale_to

        if info.category_id:
            show_delete_confirmation(
                lambda: self.delete_category(category_name, locale_from, locale_to)
            )
        else:
            show_delete_confirmation(
                lambda: self.delete_language_pair(locale_from, locale_to)
            )

    def delete_category(self, category_name, locale_from, locale_to):
        """Delete a category from current language pair and refresh list."""
        try:
            if not category_name:
                print("ERROR: Category name is empty")
                return

            if not locale_from or not locale_to:
                print("ERROR: locale_from or locale_to not set")
                return

            deleted = self._config_repo.delete_game_category(
                locale_from,
                locale_to,
                category_name,
            )

            if deleted == 0:
                print(f"WARNING: Category not found: {category_name}")

            self.load_data()
            self.populate_rv()
        except Exception as e:
            print(f"ERROR in delete_category: {e}")
            import traceback
            traceback.print_exc()

    def delete_language_pair(self, locale_from, locale_to):
        """Delete a language pair and cascade-delete linked categories and vocabulary."""
        try:
            app = App.get_running_app()

            if not locale_from or not locale_to:
                print("ERROR: locale_from or locale_to is empty")
                return

            deleted = self._config_repo.delete_language_pair(locale_from, locale_to)
            if deleted == 0:
                print(f"WARNING: Language pair not found: {locale_from}-{locale_to}")

            # If the deleted pair was selected in app state, clear it.
            if app.locale_from == locale_from and app.locale_to == locale_to:
                app.locale_from = ''
                app.locale_to = ''

            # Root list may have changed, force root view refresh.
            self.path = 'root'
            self.navigation_level = 'main'
            self.selected_category_id = ''
            self.ids.breadcrumb_view.data = []
            self.load_data()
            self.populate_rv()
        except Exception as e:
            print(f"ERROR in delete_language_pair: {e}")
            import traceback
            traceback.print_exc()

    def add_category(self):
        """Navigate to category add screen."""
        try:
            app = self._get_app()
            app.next_screen('category_add_screen')
        except Exception as e:
            print(f"ERROR in add_category: {e}")
            import traceback
            traceback.print_exc()

    def add_language_pair(self):
        """Navigate to language pair add screen."""
        try:
            app = self._get_app()
            app.next_screen('language_pair_add_screen')
        except Exception as e:
            print(f"ERROR in add_language_pair: {e}")
            import traceback
            traceback.print_exc()

    def primary_action(self):
        """Run the bottom bar FAB action for the current navigation level."""
        if self.navigation_level == 'main':
            self.add_language_pair()
        elif self.navigation_level == 'categories':
            self.add_category()
        elif self.navigation_level == 'games':
            self._get_app().next_screen('dictionary_management_screen')

    def open_export(self, info):
        """Open the export screen for a specific language pair."""
        try:
            app = self._get_app()
            export_screen = self._get_screen('language_pair_export_screen')
            if not export_screen:
                return

            export_screen.locale_from = info.locale_from
            export_screen.locale_to = info.locale_to
            export_screen.pair_name = info.text
            export_screen.file_path = ''
            app.next_screen('language_pair_export_screen')
        except Exception as e:
            print(f"ERROR in open_export: {e}")
            import traceback
            traceback.print_exc()

    def open_import(self):
        """Open the import screen."""
        try:
            app = self._get_app()
            import_screen = self._get_screen('language_pair_import_screen')
            if not import_screen:
                return

            import_screen.file_path = ''
            app.next_screen('language_pair_import_screen')
        except Exception as e:
            print(f"ERROR in open_import: {e}")
            import traceback
            traceback.print_exc()

    def on_filter_text(self, text):
        """Filter data based on text input."""
        self._filter_text = text.lower().strip()
        self._update_filtered_data()

    def _update_filtered_data(self):
        """Update filtered data and repopulate RecycleView."""
        if not self._filter_text:
            filtered_data = self.data[:]
        else:
            filtered_data = [
                item for item in self.data
                if self._filter_text in str(item.get('text', '')).lower()
            ]
        self.filtered_data = [
            dict(item, row_index=index) for index, item in enumerate(filtered_data)
        ]
        self.populate_rv()

    def populate_rv(self):
        """Populate the RecycleView with data."""
        try:
            if not hasattr(self, 'ids') or 'recycle_view' not in self.ids:
                print("ERROR: recycle_view not found in ids, retrying...")
                Clock.schedule_once(lambda dt: self.populate_rv(), 0.2)
                return

            self.ids.recycle_view.data = self.filtered_data
        except Exception as e:
            print(f"ERROR in populate_rv: {e}")
            import traceback
            traceback.print_exc()
