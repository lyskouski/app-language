# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging

from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.properties import NumericProperty, StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen
from kivy.uix.stacklayout import StackLayout

logger = logging.getLogger(__name__)


class GameTile(ButtonBehavior, BoxLayout):
    """Square card of a game: large icon above its localized name."""
    text = StringProperty('')
    icon = NumericProperty(0)
    route_path = StringProperty('')
    source = StringProperty('')


class GameTileLayout(StackLayout):
    """Even grid of square tiles, recalculated on resize and rotation (as in the Checking game)."""
    tile_side = NumericProperty(dp(150))

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(width=self._update_tile_side, spacing=self._update_tile_side)

    def _update_tile_side(self, *_):
        available = self.width - self.padding[0] - self.padding[2]
        columns = max(2, int(available // dp(180)))
        self.tile_side = max(dp(100), min(dp(220), (available - self.spacing[0] * (columns - 1)) / columns - 1))


class GameSelectionScreen(Screen):
    """Third navigation level: games available for the selected dictionary."""
    category_id = StringProperty('')
    category_name = StringProperty('')

    def open_for_category(self, category_id, category_name):
        """Called by the main screen before navigation: scope the screen to a dictionary."""
        self.category_id = str(category_id or '')
        self.category_name = category_name or ''

    def on_enter(self):
        self.load_data()

    def load_data(self):
        """Load the games of the selected dictionary and prepare its study set."""
        try:
            tiles = self.ids.tiles
            tiles.clear_widgets()
            if not self.category_id:
                return

            app = App.get_running_app()
            games = app.container.config_repository().get_games_for_category(int(self.category_id))

            if not app.custom_selection_active and games:
                vocabulary_source = games[0].get('source', '')
                if vocabulary_source:
                    app.init_store(vocabulary_source)

            for game in games:
                tile = GameTile(
                    text=game['text'],
                    icon=game.get('icon', 0),
                    route_path=game['route_path'],
                    source=game.get('source', ''),
                )
                tile.bind(on_release=self.play_game)
                tiles.add_widget(tile)
        except Exception as e:
            logger.exception(f"GameSelectionScreen.load_data failed: {e}")

    def _get_screen(self, screen_name):
        app = App.get_running_app()
        if not app or not app.root or screen_name not in app.root.screen_names:
            return None
        return app.root.get_screen(screen_name)

    def play_game(self, tile):
        """Navigate to the game screen of a tile."""
        try:
            app = App.get_running_app()
            # Category-scoped games (e.g. Reading) need no study set: open them directly
            target = self._get_screen(tile.route_path)
            if target is not None and hasattr(target, 'open_for_category'):
                target.open_for_category(self.category_id, tile.source)
                app.next_screen(tile.route_path)
                return

            app.next_screen('loading_screen')
            Clock.schedule_once(
                lambda dt: app.next_screen(tile.route_path, self._get_screen('loading_screen')),
                1
            )
        except Exception as e:
            logger.exception(f"play_game failed: {e}")

    def manage_dictionary(self):
        App.get_running_app().next_screen('dictionary_management_screen')

    def go_back(self):
        App.get_running_app().next_screen('main_screen')
