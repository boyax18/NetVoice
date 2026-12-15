#!/usr/bin/env python3
"""Permanent NetVoice download QR code (Python standard library only).

  python release/tools/make_qr.py            # writes release/qr/* and website/assets/netvoice-qr.*

A compact QR Code Model 2 encoder (ISO/IEC 18004): byte mode, versions 1-10, error-correction level H by default
so a printed copy still scans when partly worn. The encoded text is the permanent website address, never an APK
link, so the code stays valid for every future release.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEBSITE = "https://boyax18.github.io/NetVoice/"

# (EC codewords per block, [(block count, data codewords per block), ...]) for versions 1-10.
_BLOCKS = {
    "L": [(7, [(1, 19)]), (10, [(1, 34)]), (15, [(1, 55)]), (20, [(1, 80)]), (26, [(1, 108)]),
          (18, [(2, 68)]), (20, [(2, 78)]), (24, [(2, 97)]), (30, [(2, 116)]), (18, [(2, 68), (2, 69)])],
    "M": [(10, [(1, 16)]), (16, [(1, 28)]), (26, [(1, 44)]), (18, [(2, 32)]), (24, [(2, 43)]),
          (16, [(4, 27)]), (18, [(4, 31)]), (22, [(2, 38), (2, 39)]), (22, [(3, 36), (2, 37)]), (26, [(4, 43), (1, 44)])],
    "Q": [(13, [(1, 13)]), (22, [(1, 22)]), (18, [(2, 17)]), (26, [(2, 24)]), (18, [(2, 15), (2, 16)]),
          (24, [(4, 19)]), (18, [(2, 14), (4, 15)]), (22, [(4, 18), (2, 19)]), (20, [(4, 16), (4, 17)]), (24, [(6, 19), (2, 20)])],
    "H": [(17, [(1, 9)]), (28, [(1, 16)]), (22, [(2, 13)]), (16, [(4, 9)]), (22, [(2, 11), (2, 12)]),
          (28, [(4, 15)]), (26, [(4, 13), (1, 14)]), (26, [(4, 14), (2, 15)]), (24, [(4, 12), (4, 13)]), (28, [(6, 15), (2, 16)])],
}
_ALIGNMENT = [[], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]]
_FORMAT_LEVEL = {"L": 1, "M": 0, "Q": 3, "H": 2}


# ---------------------------------------------------------------------------------------------- Reed-Solomon
def _gf_multiply(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_multiply(root, 0x02)
    return result


def rs_remainder(data: list[int], degree: int) -> list[int]:
    divisor = rs_divisor(degree)
    result = [0] * degree
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coefficient in enumerate(divisor):
            result[i] ^= _gf_multiply(coefficient, factor)
    return result


# ---------------------------------------------------------------------------------------------- BCH codes
def format_bits(level: str, mask: int) -> int:
    data = _FORMAT_LEVEL[level] << 3 | mask
    remainder = data
    for _ in range(10):
        remainder = (remainder << 1) ^ ((remainder >> 9) * 0x537)
    return (data << 10 | remainder) ^ 0x5412


def version_bits(version: int) -> int:
    remainder = version
    for _ in range(12):
        remainder = (remainder << 1) ^ ((remainder >> 11) * 0x1F25)
    return version << 12 | remainder


# ---------------------------------------------------------------------------------------------- encoding
def _capacity(version: int, level: str) -> int:
    return sum(count * size for count, size in _BLOCKS[level][version - 1][1])


def data_codewords(payload: bytes, version: int, level: str) -> list[int]:
    count_bits = 8 if version <= 9 else 16
    bits: list[int] = []

    def put(value: int, length: int) -> None:
        bits.extend((value >> i) & 1 for i in reversed(range(length)))

    put(0b0100, 4)
    put(len(payload), count_bits)
    for byte in payload:
        put(byte, 8)
    capacity = _capacity(version, level) * 8
    if len(bits) > capacity:
        raise ValueError("payload too long for this version")
    put(0, min(4, capacity - len(bits)))
    put(0, (8 - len(bits) % 8) % 8)
    codewords = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(codewords) < _capacity(version, level):
        codewords.append(pad)
        pad ^= 0xEC ^ 0x11
    return codewords


def interleave(codewords: list[int], version: int, level: str) -> list[int]:
    ec_length, groups = _BLOCKS[level][version - 1]
    blocks, position = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(codewords[position:position + size])
            position += size
    ecc = [rs_remainder(block, ec_length) for block in blocks]
    result = []
    for i in range(max(len(b) for b in blocks)):
        result += [block[i] for block in blocks if i < len(block)]
    for i in range(ec_length):
        result += [block[i] for block in ecc]
    return result


class QrCode:
    def __init__(self, text: str, level: str = "H", mask: int | None = None) -> None:
        payload = text.encode("utf-8")
        for version in range(1, 11):
            if 4 + (8 if version <= 9 else 16) + 8 * len(payload) <= _capacity(version, level) * 8:
                break
        else:
            raise ValueError("text too long for versions 1-10")
        self.text, self.level, self.version = text, level, version
        self.size = version * 4 + 17
        self.modules = [[False] * self.size for _ in range(self.size)]
        self.function = [[False] * self.size for _ in range(self.size)]
        self._function_patterns()
        self._draw_codewords(interleave(data_codewords(payload, version, level), version, level))
        if mask is None:
            mask = min(range(8), key=self._score_mask)
        self.mask = mask
        self._apply_mask(mask)
        self._draw_format(mask)

    # ---------------------------------------------------------------- function patterns
    def _set(self, x: int, y: int, dark: bool) -> None:
        self.modules[y][x] = dark
        self.function[y][x] = True

    def _function_patterns(self) -> None:
        for i in range(self.size):
            self._set(6, i, i % 2 == 0)
            self._set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (self.size - 4, 3), (3, self.size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < self.size and 0 <= y < self.size:
                        self._set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        positions = _ALIGNMENT[self.version - 1]
        last = len(positions) - 1
        for i, ax in enumerate(positions):
            for j, ay in enumerate(positions):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self._draw_format(0)  # reserves the format areas; redrawn with the chosen mask
        if self.version >= 7:
            bits = version_bits(self.version)
            for i in range(18):
                dark = (bits >> i) & 1 == 1
                a, b = self.size - 11 + i % 3, i // 3
                self._set(a, b, dark)
                self._set(b, a, dark)

    def _draw_format(self, mask: int) -> None:
        bits = format_bits(self.level, mask)
        bit = lambda i: (bits >> i) & 1 == 1  # noqa: E731
        for i in range(6):
            self._set(8, i, bit(i))
        self._set(8, 7, bit(6))
        self._set(8, 8, bit(7))
        self._set(7, 8, bit(8))
        for i in range(9, 15):
            self._set(14 - i, 8, bit(i))
        for i in range(8):
            self._set(self.size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self._set(8, self.size - 15 + i, bit(i))
        self._set(8, self.size - 8, True)  # the dark module

    # ---------------------------------------------------------------- data and masking
    def _draw_codewords(self, data: list[int]) -> None:
        index, total = 0, len(data) * 8
        right = self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vertical in range(self.size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = self.size - 1 - vertical if upward else vertical
                    if not self.function[y][x] and index < total:
                        self.modules[y][x] = (data[index >> 3] >> (7 - (index & 7))) & 1 == 1
                        index += 1
            right -= 2

    @staticmethod
    def _mask_bit(mask: int, x: int, y: int) -> bool:
        return [
            (x + y) % 2 == 0, y % 2 == 0, x % 3 == 0, (x + y) % 3 == 0, (x // 3 + y // 2) % 2 == 0,
            x * y % 2 + x * y % 3 == 0, (x * y % 2 + x * y % 3) % 2 == 0, ((x + y) % 2 + x * y % 3) % 2 == 0,
        ][mask]

    def _apply_mask(self, mask: int) -> None:
        for y in range(self.size):
            for x in range(self.size):
                if not self.function[y][x] and self._mask_bit(mask, x, y):
                    self.modules[y][x] = not self.modules[y][x]

    def _score_mask(self, mask: int) -> int:
        self._apply_mask(mask)
        self._draw_format(mask)
        score = penalty(self.modules)
        self._apply_mask(mask)  # XOR again restores the unmasked data
        return score

    # ---------------------------------------------------------------- output
    def svg(self, border: int = 4) -> str:
        full = self.size + 2 * border
        path = "".join(f"M{x + border},{y + border}h1v1h-1z" for y in range(self.size) for x in range(self.size) if self.modules[y][x])
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {full} {full}" width="{full * 10}" height="{full * 10}" '
            'shape-rendering="crispEdges" role="img" aria-labelledby="t">\n'
            f'<title id="t">QR code: {self.text}</title>\n'
            f'<rect width="{full}" height="{full}" fill="#ffffff"/>\n<path fill="#000000" d="{path}"/>\n</svg>\n'
        )

    def png(self, scale: int = 16, border: int = 4) -> bytes:
        full = (self.size + 2 * border) * scale
        rows = []
        for y in range(full):
            my = y // scale - border
            row = bytearray([0])  # filter type None
            for x in range(full):
                mx = x // scale - border
                dark = 0 <= mx < self.size and 0 <= my < self.size and self.modules[my][mx]
                row.append(0 if dark else 255)
            rows.append(bytes(row))

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

        header = struct.pack(">IIBBBBB", full, full, 8, 0, 0, 0, 0)  # 8-bit greyscale
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")

    def text_matrix(self) -> str:
        return "\n".join("".join("#" if cell else "." for cell in row) for row in self.modules) + "\n"


def penalty(modules: list[list[bool]]) -> int:
    """ISO/IEC 18004 mask penalty (N1 runs, N2 blocks, N3 finder-like patterns, N4 balance)."""
    size = len(modules)
    score = 0
    lines = [row for row in modules] + [[modules[y][x] for y in range(size)] for x in range(size)]
    finder_a = [True, False, True, True, True, False, True, False, False, False, False]
    finder_b = finder_a[::-1]
    for line in lines:
        run, previous = 0, None
        for cell in line:
            if cell == previous:
                run += 1
            else:
                if run >= 5:
                    score += 3 + run - 5
                run, previous = 1, cell
        if run >= 5:
            score += 3 + run - 5
        for i in range(size - 10):
            window = line[i:i + 11]
            if window == finder_a or window == finder_b:
                score += 40
    for y in range(size - 1):
        for x in range(size - 1):
            if modules[y][x] == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                score += 3
    dark = sum(cell for row in modules for cell in row)
    score += 10 * (abs(dark * 20 - size * size * 10) // (size * size))
    return score


def main() -> int:
    code = QrCode(WEBSITE)
    outputs = {
        ROOT / "release" / "qr" / "netvoice-qr.svg": code.svg().encode("utf-8"),
        ROOT / "release" / "qr" / "netvoice-qr.png": code.png(),
        ROOT / "release" / "qr" / "netvoice-qr.txt": code.text_matrix().encode("ascii"),
        ROOT / "website" / "assets" / "netvoice-qr.svg": code.svg().encode("utf-8"),
        ROOT / "website" / "assets" / "netvoice-qr.png": code.png(),
    }
    for path, data in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(f"QR for {WEBSITE}: version {code.version}-{code.level}, {code.size}x{code.size} modules, mask {code.mask}")
    for path in outputs:
        print(f"  wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
