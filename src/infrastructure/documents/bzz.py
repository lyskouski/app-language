# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""
BZZ decompression of DjVu (DjVu v3 specification): a Burrows-Wheeler transformed block,
coded with an adaptive move-to-front model by the ZP binary arithmetic coder.
"""

# ZP-Coder state machine (DjVu v3 specification, ZP-Coder table): probability, MPS threshold,
# next state after an MPS and after an LPS
_P = (
    0x8000, 0x8000, 0x8000, 0x6bbd, 0x6bbd, 0x5d45, 0x5d45, 0x51b9, 0x51b9, 0x4813, 0x4813, 0x3fd5,
    0x3fd5, 0x38b1, 0x38b1, 0x3275, 0x3275, 0x2cfd, 0x2cfd, 0x2825, 0x2825, 0x23ab, 0x23ab, 0x1f87,
    0x1f87, 0x1bbb, 0x1bbb, 0x1845, 0x1845, 0x1523, 0x1523, 0x1253, 0x1253, 0x0fcf, 0x0fcf, 0x0d95,
    0x0d95, 0x0b9d, 0x0b9d, 0x09e3, 0x09e3, 0x0861, 0x0861, 0x0711, 0x0711, 0x05f1, 0x05f1, 0x04f9,
    0x04f9, 0x0425, 0x0425, 0x0371, 0x0371, 0x02d9, 0x02d9, 0x0259, 0x0259, 0x01ed, 0x01ed, 0x0193,
    0x0193, 0x0149, 0x0149, 0x010b, 0x010b, 0x00d5, 0x00d5, 0x00a5, 0x00a5, 0x007b, 0x007b, 0x0057,
    0x0057, 0x003b, 0x003b, 0x0023, 0x0023, 0x0013, 0x0013, 0x0007, 0x0007, 0x0001, 0x0001, 0x5695,
    0x24ee, 0x8000, 0x0d30, 0x481a, 0x0481, 0x3579, 0x017a, 0x24ef, 0x007b, 0x1978, 0x0028, 0x10ca,
    0x000d, 0x0b5d, 0x0034, 0x078a, 0x00a0, 0x050f, 0x0117, 0x0358, 0x01ea, 0x0234, 0x0144, 0x0173,
    0x0234, 0x00f5, 0x0353, 0x00a1, 0x05c5, 0x011a, 0x03cf, 0x01aa, 0x0285, 0x0286, 0x01ab, 0x03d3,
    0x011a, 0x05c5, 0x00ba, 0x08ad, 0x007a, 0x0ccc, 0x01eb, 0x1302, 0x02e6, 0x1b81, 0x045e, 0x24ef,
    0x0690, 0x2865, 0x09de, 0x3987, 0x0dc8, 0x2c99, 0x10ca, 0x3b5f, 0x0b5d, 0x5695, 0x078a, 0x8000,
    0x050f, 0x24ee, 0x0358, 0x0d30, 0x0234, 0x0481, 0x0173, 0x017a, 0x00f5, 0x007b, 0x00a1, 0x0028,
    0x011a, 0x000d, 0x01aa, 0x0034, 0x0286, 0x00a0, 0x03d3, 0x0117, 0x05c5, 0x01ea, 0x08ad, 0x0144,
    0x0ccc, 0x0234, 0x1302, 0x0353, 0x1b81, 0x05c5, 0x24ef, 0x03cf, 0x2b74, 0x0285, 0x201d, 0x01ab,
    0x1715, 0x011a, 0x0fb7, 0x00ba, 0x0a67, 0x01eb, 0x06e7, 0x02e6, 0x0496, 0x045e, 0x030d, 0x0690,
    0x0206, 0x09de, 0x0155, 0x0dc8, 0x00e1, 0x2b74, 0x0094, 0x201d, 0x0188, 0x1715, 0x0252, 0x0fb7,
    0x0383, 0x0a67, 0x0547, 0x06e7, 0x07e2, 0x0496, 0x0bc0, 0x030d, 0x1178, 0x0206, 0x19da, 0x0155,
    0x24ef, 0x00e1, 0x320e, 0x0094, 0x432a, 0x0188, 0x447d, 0x0252, 0x5ece, 0x0383, 0x8000, 0x0547,
    0x481a, 0x07e2, 0x3579, 0x0bc0, 0x24ef, 0x1178, 0x1978, 0x19da, 0x2865, 0x24ef, 0x3987, 0x320e,
    0x2c99, 0x432a, 0x3b5f, 0x447d, 0x5695, 0x5ece, 0x8000, 0x8000, 0x5695, 0x481a, 0x481a, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000,
)
_M = (
    0x0000, 0x0000, 0x0000, 0x10a5, 0x10a5, 0x1f28, 0x1f28, 0x2bd3, 0x2bd3, 0x36e3, 0x36e3, 0x408c,
    0x408c, 0x48fd, 0x48fd, 0x505d, 0x505d, 0x56d0, 0x56d0, 0x5c71, 0x5c71, 0x615b, 0x615b, 0x65a5,
    0x65a5, 0x6962, 0x6962, 0x6ca2, 0x6ca2, 0x6f74, 0x6f74, 0x71e6, 0x71e6, 0x7404, 0x7404, 0x75d6,
    0x75d6, 0x7768, 0x7768, 0x78c2, 0x78c2, 0x79ea, 0x79ea, 0x7ae7, 0x7ae7, 0x7bbe, 0x7bbe, 0x7c75,
    0x7c75, 0x7d0f, 0x7d0f, 0x7d91, 0x7d91, 0x7dfe, 0x7dfe, 0x7e5a, 0x7e5a, 0x7ea6, 0x7ea6, 0x7ee6,
    0x7ee6, 0x7f1a, 0x7f1a, 0x7f45, 0x7f45, 0x7f6b, 0x7f6b, 0x7f8d, 0x7f8d, 0x7faa, 0x7faa, 0x7fc3,
    0x7fc3, 0x7fd7, 0x7fd7, 0x7fe7, 0x7fe7, 0x7ff2, 0x7ff2, 0x7ffa, 0x7ffa, 0x7fff, 0x7fff, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000, 0x0000,
    0x0000, 0x0000, 0x0000, 0x0000,
)
_UP = (
    84, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21,
    22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41,
    42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61,
    62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81,
    82, 81, 82, 9, 86, 5, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 82, 99, 76, 101,
    70, 103, 66, 105, 106, 107, 66, 109, 60, 111, 56, 69, 114, 65, 116, 61, 118, 57, 120, 53,
    122, 49, 124, 43, 72, 39, 60, 33, 56, 29, 52, 23, 48, 23, 42, 137, 38, 21, 140, 15,
    142, 9, 144, 141, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 70, 157, 66, 81, 62, 75,
    58, 69, 54, 65, 50, 167, 44, 65, 40, 59, 34, 55, 30, 175, 24, 177, 178, 179, 180, 181,
    182, 183, 184, 69, 186, 59, 188, 55, 190, 51, 192, 47, 194, 41, 196, 37, 198, 199, 72, 201,
    62, 203, 58, 205, 54, 207, 50, 209, 46, 211, 40, 213, 36, 215, 30, 217, 26, 219, 20, 71,
    14, 61, 14, 57, 8, 53, 228, 49, 230, 45, 232, 39, 234, 35, 138, 29, 24, 25, 240, 19,
    22, 13, 16, 13, 10, 7, 244, 249, 10, 89, 230, 0, 0, 0, 0, 0,
)
_DN = (
    145, 4, 3, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17,
    18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37,
    38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57,
    58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77,
    78, 79, 80, 85, 226, 6, 176, 143, 138, 141, 112, 135, 104, 133, 100, 129, 98, 127, 72, 125,
    102, 123, 60, 121, 110, 119, 108, 117, 54, 115, 48, 113, 134, 59, 132, 55, 130, 51, 128, 47,
    126, 41, 62, 37, 66, 31, 54, 25, 50, 131, 46, 17, 40, 15, 136, 7, 32, 139, 172, 9,
    170, 85, 168, 248, 166, 247, 164, 197, 162, 95, 160, 173, 158, 165, 156, 161, 60, 159, 56, 71,
    52, 163, 48, 59, 42, 171, 38, 169, 32, 53, 26, 47, 174, 193, 18, 191, 222, 189, 218, 187,
    216, 185, 214, 61, 212, 53, 210, 49, 208, 45, 206, 39, 204, 195, 202, 31, 200, 243, 64, 239,
    56, 237, 52, 235, 48, 233, 44, 231, 38, 229, 34, 227, 28, 225, 22, 223, 16, 221, 220, 63,
    8, 55, 224, 51, 2, 47, 87, 43, 246, 37, 244, 33, 238, 27, 236, 21, 16, 15, 8, 241,
    242, 7, 10, 245, 2, 1, 83, 250, 2, 143, 246, 0, 0, 0, 0, 0,
)

MAX_BLOCK_SIZE = 4096 * 1024
_CONTEXT_IDS = 3
_FREQ_MAX = 4
_RANGE_BITS = (1, 2, 3, 4, 5, 6, 7)


class BzzError(ValueError):
    pass


def bzz_decompress(data: bytes, max_size: int = 64 * 1024 * 1024) -> bytes:
    """
    Decompress a BZZ stream. The ZP decoder state lives in closure variables:
    decoding is bit by bit, so attribute and method lookups would dominate the time.
    """
    length = len(data)
    p_table, m_table, up_table, dn_table = _P, _M, _UP, _DN
    contexts = bytearray(300)

    position = min(length, 2)
    a = 0
    code = ((data[0] if length > 0 else 0xFF) << 8) | (data[1] if length > 1 else 0xFF)
    delay = 25
    scount = 0
    buffer = 0

    def preload() -> None:
        nonlocal buffer, scount, position, delay
        while scount <= 24:
            if position < length:
                byte = data[position]
                position += 1
            else:
                byte = 0xFF
                delay -= 1
                if delay < 1:
                    raise BzzError("Unexpected end of ZP data")
            buffer = ((buffer << 8) | byte) & 0xFFFFFFFF
            scount += 8

    preload()
    fence = code if code < 0x8000 else 0x7FFF

    def decode_slow(index: int, state: int, z: int) -> int:
        """A context-coded bit when the fast path (z <= fence, inlined in decode_block) does not apply."""
        nonlocal a, code, fence, scount
        mps = state & 1
        d = 0x6000 + ((z + a) >> 2)  # avoid interval reversion
        if z > d:
            z = d
        if z > code:  # LPS
            contexts[index] = dn_table[state]
            z = 0x10000 - z
            a += z
            code += z
            shift = 16 - ((~a) & 0xFFFF).bit_length()  # leading one bits of the 16-bit interval
            scount -= shift
            a = (a << shift) & 0xFFFF
            code = ((code << shift) & 0xFFFF) | ((buffer >> scount) & ((1 << shift) - 1))
            if scount < 16:
                preload()
            fence = code if code < 0x8000 else 0x7FFF
            return mps ^ 1
        if a >= m_table[state]:
            contexts[index] = up_table[state]
        scount -= 1
        a = (z << 1) & 0xFFFF
        code = ((code << 1) & 0xFFFF) | ((buffer >> scount) & 1)
        if scount < 16:
            preload()
        fence = code if code < 0x8000 else 0x7FFF
        return mps

    def decode_raw() -> int:
        """A bit with probability 1/2 (no context)."""
        nonlocal a, code, fence, scount
        z = 0x8000 + (a >> 1)
        if z > code:
            z = 0x10000 - z
            a += z
            code += z
            shift = 16 - ((~a) & 0xFFFF).bit_length()
            scount -= shift
            a = (a << shift) & 0xFFFF
            code = ((code << shift) & 0xFFFF) | ((buffer >> scount) & ((1 << shift) - 1))
            bit = 1
        else:
            scount -= 1
            a = (z << 1) & 0xFFFF
            code = ((code << 1) & 0xFFFF) | ((buffer >> scount) & 1)
            bit = 0
        if scount < 16:
            preload()
        fence = code if code < 0x8000 else 0x7FFF
        return bit

    def decode_block(size: int) -> bytes:
        nonlocal a
        fshift = 0
        if decode_raw():
            fshift += 1
            if decode_raw():
                fshift += 1
        mtf = list(range(256))
        freq = [0] * _FREQ_MAX
        fadd = 4
        mtfno = 3
        marker = -1
        block = bytearray(size)

        for i in range(size):
            # Each decision inlines the ZP fast path: z = a + p[state] <= fence
            index = mtfno if mtfno < _CONTEXT_IDS - 1 else _CONTEXT_IDS - 1
            state = contexts[index]
            z = a + p_table[state]
            if z <= fence:
                a = z
                bit = state & 1
            else:
                bit = decode_slow(index, state, z)
            if bit:
                mtfno = 0
            else:
                index += _CONTEXT_IDS
                state = contexts[index]
                z = a + p_table[state]
                if z <= fence:
                    a = z
                    bit = state & 1
                else:
                    bit = decode_slow(index, state, z)
                if bit:
                    mtfno = 1
                else:
                    base = 2 * _CONTEXT_IDS
                    mtfno = -1
                    for bits in _RANGE_BITS:  # ranges 2-3, 4-7, ..., 128-255
                        state = contexts[base]
                        z = a + p_table[state]
                        if z <= fence:
                            a = z
                            bit = state & 1
                        else:
                            bit = decode_slow(base, state, z)
                        if bit:
                            n, limit = 1, 1 << bits
                            while n < limit:  # binary tree of contexts after the range flag
                                index = base + n
                                state = contexts[index]
                                z = a + p_table[state]
                                if z <= fence:
                                    a = z
                                    n = (n << 1) | (state & 1)
                                else:
                                    n = (n << 1) | decode_slow(index, state, z)
                            mtfno = n
                            break
                        base += 1 << bits
                    if mtfno < 0:
                        mtfno = 256
                        marker = i
                        continue
            value = mtf[mtfno]
            block[i] = value
            # Move to front, ordered by empirical frequencies
            fadd += fadd >> fshift
            if fadd > 0x10000000:
                fadd >>= 24
                freq = [f >> 24 for f in freq]
            fc = fadd + (freq[mtfno] if mtfno < _FREQ_MAX else 0)
            k = mtfno
            if k >= _FREQ_MAX:
                mtf[_FREQ_MAX:k + 1] = mtf[_FREQ_MAX - 1:k]
                k = _FREQ_MAX - 1
            while k > 0 and fc >= freq[k - 1]:
                mtf[k] = mtf[k - 1]
                freq[k] = freq[k - 1]
                k -= 1
            mtf[k] = value
            freq[k] = fc
        return _undo_bwt(block, marker)

    out = bytearray()
    while True:
        size = 0
        for _ in range(24):
            size = (size << 1) | decode_raw()
        if size == 0:
            return bytes(out)
        if size > MAX_BLOCK_SIZE or len(out) + size > max_size:
            raise BzzError("BZZ block too large")
        out += decode_block(size)


def _undo_bwt(block: bytearray, marker: int) -> bytes:
    """Inverse Burrows-Wheeler transform; `marker` is the position of the end-of-block symbol."""
    size = len(block)
    if marker < 1 or marker >= size:
        raise BzzError("Corrupt BZZ block")
    # Undo the Burrows-Wheeler transform
    count = [0] * 256
    positions = [0] * size
    for i in range(size):
        if i != marker:
            c = block[i]
            positions[i] = (c << 24) | count[c]
            count[c] += 1
    last = 1
    for c in range(256):
        count[c], last = last, last + count[c]
    result = bytearray(size - 1)
    i = 0
    last = size - 1
    while last > 0:
        n = positions[i]
        c = n >> 24
        last -= 1
        result[last] = c
        i = count[c] + (n & 0xFFFFFF)
        if i >= size:
            raise BzzError("Corrupt BZZ block")
    if i != marker:
        raise BzzError("Corrupt BZZ block")
    return bytes(result)
