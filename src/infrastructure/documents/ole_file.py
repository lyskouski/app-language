# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import struct
from typing import Dict, List

OLE_SIGNATURE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
_FREE, _END_OF_CHAIN, _FAT_SECTOR, _DIFAT_SECTOR = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC
_NO_STREAM = 0xFFFFFFFF
_STORAGE, _STREAM, _ROOT = 1, 2, 5


class OleFileError(ValueError):
    pass


class OleFile:
    """
    Minimal reader of OLE2 compound files ([MS-CFB]; .doc, .xls, encrypted Office packages):
    lists the top-level streams and reads them. Every chain is bounds- and loop-checked.
    """

    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != OLE_SIGNATURE:
            raise OleFileError("Not an OLE compound file")
        self._data = data
        sector_shift, mini_shift = struct.unpack_from('<HH', data, 0x1E)
        if sector_shift not in (9, 12) or mini_shift != 6:
            raise OleFileError("Unsupported sector size")
        self._sector_size = 1 << sector_shift
        self._mini_size = 1 << mini_shift
        (fat_count, first_directory, _, self._mini_cutoff, first_mini_fat, mini_fat_count,
         first_difat, difat_count) = struct.unpack_from('<IIIIIIII', data, 0x2C)

        fat_sectors = [s for s in struct.unpack_from('<109I', data, 0x4C) if s < _DIFAT_SECTOR]
        sector, seen = first_difat, set()
        while sector < _DIFAT_SECTOR and len(seen) < difat_count:
            if sector in seen:
                raise OleFileError("DIFAT loop")
            seen.add(sector)
            values = struct.unpack_from(f'<{self._sector_size // 4}I', self._sector(sector))
            fat_sectors.extend(s for s in values[:-1] if s < _DIFAT_SECTOR)
            sector = values[-1]
        self._fat: List[int] = []
        for sector in fat_sectors[:fat_count]:
            self._fat.extend(struct.unpack_from(f'<{self._sector_size // 4}I', self._sector(sector)))

        directory = self._chain(first_directory)
        self._entries = [directory[i:i + 128] for i in range(0, len(directory) - 127, 128)]
        if not self._entries or self._entries[0][0x42] != _ROOT:
            raise OleFileError("Missing root entry")
        root_start, root_size = struct.unpack_from('<IQ', self._entries[0], 0x74)
        self._mini_stream = self._chain(root_start)[:root_size] if root_size else b''
        mini_fat_data = self._chain(first_mini_fat) if mini_fat_count else b''
        self._mini_fat = list(struct.unpack_from(f'<{len(mini_fat_data) // 4}I', mini_fat_data))
        self._streams = self._top_level_streams()

    # ===== Public =====

    def exists(self, name: str) -> bool:
        return name in self._streams

    def names(self) -> List[str]:
        return list(self._streams)

    def read(self, name: str) -> bytes:
        entry = self._entries[self._streams[name]]  # KeyError for a missing stream
        start, size = struct.unpack_from('<IQ', entry, 0x74)
        if self._sector_size == 512:
            size &= 0xFFFFFFFF  # version 3 files may leave garbage in the high part
        if size < self._mini_cutoff:
            return self._mini_chain(start, size)
        return self._chain(start, size)

    # ===== Internals =====

    def _sector(self, index: int) -> bytes:
        offset = (index + 1) * self._sector_size
        if offset >= len(self._data):  # the last sector may be short
            raise OleFileError("Sector out of range")
        return self._data[offset:offset + self._sector_size]

    def _chain(self, start: int, size: int = -1) -> bytes:
        parts, sector, seen = [], start, set()
        while sector < _DIFAT_SECTOR and (size < 0 or len(parts) * self._sector_size < size):
            if sector in seen or sector >= len(self._fat):
                raise OleFileError("Broken sector chain")
            seen.add(sector)
            parts.append(self._sector(sector))
            sector = self._fat[sector]
        data = b''.join(parts)
        if size >= 0:
            if len(data) < size:
                raise OleFileError("Truncated stream")
            return data[:size]
        return data

    def _mini_chain(self, start: int, size: int) -> bytes:
        parts, sector, seen = [], start, set()
        while sector < _DIFAT_SECTOR and len(parts) * self._mini_size < size:
            if sector in seen or sector >= len(self._mini_fat):
                raise OleFileError("Broken mini sector chain")
            seen.add(sector)
            parts.append(self._mini_stream[sector * self._mini_size:(sector + 1) * self._mini_size])
            sector = self._mini_fat[sector]
        data = b''.join(parts)
        if len(data) < size:
            raise OleFileError("Truncated mini stream")
        return data[:size]

    def _top_level_streams(self) -> Dict[str, int]:
        streams: Dict[str, int] = {}
        pending = [struct.unpack_from('<I', self._entries[0], 0x4C)[0]]  # root's child
        seen = set()
        while pending:
            index = pending.pop()
            if index == _NO_STREAM or index in seen or index >= len(self._entries):
                continue
            seen.add(index)
            entry = self._entries[index]
            left, right = struct.unpack_from('<II', entry, 0x44)
            pending.extend((left, right))
            name_length = min(struct.unpack_from('<H', entry, 0x40)[0], 64)
            name = entry[:max(name_length - 2, 0)].decode('utf-16-le', errors='replace')
            if entry[0x42] in (_STREAM, _STORAGE):
                streams[name] = index
        return streams
