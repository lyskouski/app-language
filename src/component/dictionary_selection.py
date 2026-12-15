# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from collections.abc import Sequence

from domain.entities.vocabulary_item import VocabularyItem


def build_selected_items(
    items: Sequence[VocabularyItem],
    selected_indices: Sequence[int],
) -> list[VocabularyItem]:
    return [items[idx] for idx in sorted(selected_indices) if 0 <= idx < len(items)]
