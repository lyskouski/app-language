# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from component.dictionary_management_screen import DictionaryManagementWidget
from domain.entities.vocabulary_item import VocabularyItem

ITEMS = [
    VocabularyItem('kot', 'cat', sound='kot.mp3', image='kot.png', category='Animals'),
    VocabularyItem('pies', 'dog', sound='pies.mp3', image='pies.png', category='Animals'),
    VocabularyItem('koń', 'horse', sound='kon.mp3', image='kon.png', category='Animals'),
]


def _widget_with(items, selected):
    widget = DictionaryManagementWidget()
    widget._items = list(items)
    widget.data = widget._build_data_rows(widget._items)
    widget.selected_indices = selected
    return widget


def test_selection_keeps_sound_and_image():
    """Test that applied items keep their recordings and pictures (used by Speaking and Checking)."""
    widget = _widget_with(ITEMS, [2, 0])

    assert widget._build_selected_items() == [ITEMS[0], ITEMS[2]]


def test_selection_ignores_indices_beyond_loaded_items():
    """Test that a stale selection index does not fail the selection."""
    widget = _widget_with(ITEMS[:1], [0, 5])

    assert widget._build_selected_items() == [ITEMS[0]]
