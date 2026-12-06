# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""LZX decompression as used by Microsoft Compiled HTML Help (.chm) files."""

from typing import List, Optional, Sequence, Tuple

FRAME_SIZE = 32768
_MIN_MATCH = 2
_NUM_PRIMARY_LENGTHS = 7
_LENGTH_ELEMENTS = 249
_ALIGNED_ELEMENTS = 8
_PRETREE_ELEMENTS = 20
_POSITION_SLOTS = {15: 30, 16: 32, 17: 34, 18: 36, 19: 38, 20: 42, 21: 50}
_VERBATIM, _ALIGNED, _UNCOMPRESSED = 1, 2, 3


def _tables() -> Tuple[List[int], List[int]]:
    extra_bits, position_base = [0] * 52, [0] * 52
    j = 0
    for i in range(0, 51, 2):
        extra_bits[i] = extra_bits[i + 1] = j
        if i != 0 and j < 17:
            j += 1
    j = 0
    for i in range(51):
        position_base[i] = j
        j += 1 << extra_bits[i]
    return extra_bits, position_base


EXTRA_BITS, POSITION_BASE = _tables()


class LzxError(ValueError):
    pass


def build_decode_table(lengths: Sequence[int]) -> Tuple[Optional[List[int]], int]:
    """Canonical Huffman lookup table: entry = symbol << 5 | code length, -1 for unused codes."""
    max_bits = max(lengths) if lengths else 0
    if max_bits == 0:
        return None, 0
    size = 1 << max_bits
    table = [-1] * size
    code, previous_length = 0, 0
    for length, symbol in sorted((length, symbol) for symbol, length in enumerate(lengths) if length):
        code <<= length - previous_length
        previous_length = length
        span = 1 << (max_bits - length)
        start = code * span
        if start + span > size:
            raise LzxError("Over-subscribed Huffman code")
        table[start:start + span] = [symbol << 5 | length] * span
        code += 1
    return table, max_bits


class LzxDecoder:
    """
    LZX decoder for one CHM content section: frames of 32 KB, a state reset every
    `frames_per_reset` frames, frame start offsets from the reset table.
    Output is kept whole, so back references read the output itself.
    """

    def __init__(self, window_bits: int):
        if window_bits not in _POSITION_SLOTS:
            raise LzxError(f"Unsupported LZX window: 2^{window_bits}")
        self._window_size = 1 << window_bits
        self._main_elements = 256 + _POSITION_SLOTS[window_bits] * 8
        self._reset()

    def _reset(self) -> None:
        self._r = [1, 1, 1]
        self._main_lengths = [0] * self._main_elements
        self._length_lengths = [0] * _LENGTH_ELEMENTS
        self._block_type = 0
        self._block_remaining = 0
        self._block_length = 0
        self._header_read = False
        self._intel_size = 0
        self._intel_started = False
        self._main = self._length = self._aligned = (None, 0)

    # ===== Public =====

    def decompress(self, data: bytes, reset_table: Sequence[int], length: int, frames_per_reset: int,
                   limit: Optional[int] = None) -> bytes:
        """Decompress `length` bytes (or the frames covering the first `limit` bytes)."""
        self._data = data
        self._out = bytearray()
        target = length if limit is None else min(length, limit)
        frames = (target + FRAME_SIZE - 1) // FRAME_SIZE
        intel_frames: List[Tuple[int, int, int]] = []  # (frame, intel file size, frame index since reset)
        frames_per_reset = max(frames_per_reset, 1)
        self._buffer = self._bits = self._position = 0

        for frame in range(frames):
            if frame % frames_per_reset == 0:
                self._reset()
            if frame < len(reset_table):
                self._seek(reset_table[frame])
            else:
                self._align()
            if not self._header_read:
                self._header_read = True
                if self._read(1):
                    self._intel_size = (self._read(16) << 16) | self._read(16)
            frame_end = min((frame + 1) * FRAME_SIZE, length)
            while len(self._out) < frame_end:
                if self._block_remaining <= 0:
                    self._read_block_header()
                if self._block_type == _UNCOMPRESSED:
                    self._copy_uncompressed(frame_end)
                else:
                    self._decode_compressed(frame_end)
            if self._intel_started and self._intel_size:
                intel_frames.append((frame, self._intel_size, frame % frames_per_reset))

        result = self._out[:frames * FRAME_SIZE if limit is not None else length]
        if len(result) > length:
            del result[length:]
        for frame, intel_size, index in intel_frames:
            self._undo_e8(result, frame, intel_size, index)
        self._data = b''
        self._out = bytearray()
        return bytes(result)

    # ===== Bitstream (16-bit little-endian words, most significant bit first) =====

    def _seek(self, offset: int) -> None:
        if offset < 0 or offset > len(self._data):
            raise LzxError("Reset table offset out of range")
        self._position, self._buffer, self._bits = offset, 0, 0

    def _align(self) -> None:
        self._bits -= self._bits & 15
        self._buffer &= (1 << self._bits) - 1

    def _fill(self) -> None:
        data, position = self._data, self._position
        while self._bits < 17:
            word = data[position] | (data[position + 1] << 8) if position + 1 < len(data) else \
                (data[position] if position < len(data) else 0)
            self._buffer = ((self._buffer << 16) | word) & 0xFFFFFFFFFFFF
            self._bits += 16
            position += 2
        self._position = position

    def _read(self, count: int) -> int:
        if count == 0:
            return 0
        if self._bits < count:
            self._fill()
        self._bits -= count
        return (self._buffer >> self._bits) & ((1 << count) - 1)

    def _decode(self, tree: Tuple[Optional[List[int]], int]) -> int:
        table, max_bits = tree
        if table is None:
            raise LzxError("Empty Huffman tree used")
        if self._bits < 17:
            self._fill()
        entry = table[(self._buffer >> (self._bits - max_bits)) & ((1 << max_bits) - 1)]
        if entry < 0:
            raise LzxError("Invalid Huffman code")
        self._bits -= entry & 31
        return entry >> 5

    # ===== Blocks =====

    def _read_block_header(self) -> None:
        if self._block_type == _UNCOMPRESSED and self._block_length & 1:
            self._position += 1  # padding after an odd-sized uncompressed block
        block_type = self._read(3)
        block_length = (self._read(16) << 8) | self._read(8)
        if block_length == 0:
            raise LzxError("Empty LZX block")
        self._block_type, self._block_length, self._block_remaining = block_type, block_length, block_length
        if block_type == _ALIGNED:
            self._aligned = build_decode_table([self._read(3) for _ in range(_ALIGNED_ELEMENTS)])
        if block_type in (_VERBATIM, _ALIGNED):
            self._read_lengths(self._main_lengths, 0, 256)
            self._read_lengths(self._main_lengths, 256, self._main_elements)
            self._main = build_decode_table(self._main_lengths)
            if self._main_lengths[0xE8]:
                self._intel_started = True
            self._read_lengths(self._length_lengths, 0, _LENGTH_ELEMENTS)
            self._length = build_decode_table(self._length_lengths)
        elif block_type == _UNCOMPRESSED:
            self._intel_started = True
            # Padding of 1-16 bits up to the next 16-bit boundary, then R0-R2
            if self._bits < 17:
                self._fill()
            consumed = self._position * 8 - self._bits
            consumed += 16 - (consumed & 15)
            self._position, self._buffer, self._bits = consumed // 8, 0, 0
            header = self._data[self._position:self._position + 12]
            if len(header) < 12:
                raise LzxError("Truncated uncompressed block")
            self._r = [int.from_bytes(header[i:i + 4], 'little') for i in (0, 4, 8)]
            self._position += 12
        else:
            raise LzxError(f"Invalid LZX block type {block_type}")

    def _read_lengths(self, lengths: List[int], first: int, last: int) -> None:
        pretree = build_decode_table([self._read(4) for _ in range(_PRETREE_ELEMENTS)])
        x = first
        while x < last:
            z = self._decode(pretree)
            if z == 17:
                run = min(self._read(4) + 4, last - x)
                lengths[x:x + run] = [0] * run
                x += run
            elif z == 18:
                run = min(self._read(5) + 20, last - x)
                lengths[x:x + run] = [0] * run
                x += run
            elif z == 19:
                run = min(self._read(1) + 4, last - x)
                value = (lengths[x] - self._decode(pretree)) % 17
                lengths[x:x + run] = [value] * run
                x += run
            else:
                lengths[x] = (lengths[x] - z) % 17
                x += 1

    def _copy_uncompressed(self, frame_end: int) -> None:
        count = min(self._block_remaining, frame_end - len(self._out))
        chunk = self._data[self._position:self._position + count]
        if len(chunk) < count:
            raise LzxError("Truncated uncompressed block")
        self._out += chunk
        self._position += count
        self._block_remaining -= count

    def _decode_compressed(self, frame_end: int) -> None:
        # Hot loop: bit reader state lives in locals and is written back at the end
        out = self._out
        data = self._data
        data_length = len(data)
        main_table, main_bits = self._main
        if main_table is None:
            raise LzxError("Empty main tree")
        main_mask = (1 << main_bits) - 1
        length_table, length_bits = self._length
        length_mask = (1 << length_bits) - 1
        aligned = self._block_type == _ALIGNED
        aligned_table, aligned_bits = self._aligned
        aligned_mask = (1 << aligned_bits) - 1
        r0, r1, r2 = self._r
        remaining = self._block_remaining
        extra_bits, position_base = EXTRA_BITS, POSITION_BASE
        window_size = self._window_size
        buffer, bits, position = self._buffer, self._bits, self._position
        produced = len(out)

        while remaining > 0 and produced < frame_end:
            if bits < 17:
                while bits < 17:
                    if position + 1 < data_length:
                        word = data[position] | (data[position + 1] << 8)
                    else:
                        word = data[position] if position < data_length else 0
                    buffer = ((buffer << 16) | word) & 0xFFFFFFFFFFFF
                    bits += 16
                    position += 2
            entry = main_table[(buffer >> (bits - main_bits)) & main_mask]
            if entry < 0:
                raise LzxError("Invalid Huffman code")
            bits -= entry & 31
            symbol = entry >> 5
            if symbol < 256:
                out.append(symbol)
                produced += 1
                remaining -= 1
                continue

            symbol -= 256
            match_length = symbol & 7
            slot = symbol >> 3
            # Up to three more reads (length, extra bits, aligned bits): at most 16 + 17 + 3 bits
            while bits < 48:
                if position + 1 < data_length:
                    word = data[position] | (data[position + 1] << 8)
                else:
                    word = data[position] if position < data_length else 0
                buffer = ((buffer << 16) | word) & 0xFFFFFFFFFFFFFFFF
                bits += 16
                position += 2
            if match_length == _NUM_PRIMARY_LENGTHS:
                if length_table is None:
                    raise LzxError("Empty length tree used")
                entry = length_table[(buffer >> (bits - length_bits)) & length_mask]
                if entry < 0:
                    raise LzxError("Invalid Huffman code")
                bits -= entry & 31
                match_length += entry >> 5
            match_length += _MIN_MATCH

            if slot > 2:
                extra = extra_bits[slot]
                offset = position_base[slot] - 2
                if aligned and extra >= 3:
                    if extra > 3:
                        bits -= extra - 3
                        offset += ((buffer >> bits) & ((1 << (extra - 3)) - 1)) << 3
                    if aligned_table is None:
                        raise LzxError("Empty aligned tree used")
                    entry = aligned_table[(buffer >> (bits - aligned_bits)) & aligned_mask]
                    if entry < 0:
                        raise LzxError("Invalid Huffman code")
                    bits -= entry & 31
                    offset += entry >> 5
                elif extra:
                    bits -= extra
                    offset += (buffer >> bits) & ((1 << extra) - 1)
                r2, r1, r0 = r1, r0, offset
            elif slot == 0:
                offset = r0
            elif slot == 1:
                offset = r1
                r1, r0 = r0, offset
            else:
                offset = r2
                r2, r0 = r0, offset

            start = produced - offset
            if offset <= 0 or start < 0 or offset > window_size:
                raise LzxError("Match offset out of range")
            if offset >= match_length:
                out += out[start:start + match_length]
            else:  # overlapping copy repeats the last `offset` bytes
                out += (out[start:] * (match_length // offset + 1))[:match_length]
            produced += match_length
            remaining -= match_length
            buffer &= (1 << bits) - 1

        self._buffer, self._bits, self._position = buffer & ((1 << bits) - 1), bits, position
        self._r = [r0, r1, r2]
        self._block_remaining = remaining

    # ===== x86 call translation =====

    @staticmethod
    def _undo_e8(data: bytearray, frame: int, intel_size: int, index: int) -> None:
        start = frame * FRAME_SIZE
        end = min(start + FRAME_SIZE, len(data))
        if end - start <= 10:
            return
        base = index * FRAME_SIZE - start
        i = start
        limit = end - 10
        while True:
            i = data.find(0xE8, i, limit)
            if i < 0:
                return
            absolute = int.from_bytes(data[i + 1:i + 5], 'little', signed=True)
            current = base + i
            if -current <= absolute < intel_size:
                relative = absolute - current if absolute >= 0 else absolute + intel_size
                data[i + 1:i + 5] = (relative & 0xFFFFFFFF).to_bytes(4, 'little')
            i += 5
