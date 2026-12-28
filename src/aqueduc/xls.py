"""The cells of a former Excel workbook (.xls, 1997 to 2003), without a dependency: texts and numbers, nothing else.

Several public lists were only published so. No formula, macro or link is read, let alone run: a cell that a
formula works out is left empty.
"""

from __future__ import annotations

import struct

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
END = 0xFFFFFFFC  # and above: not a sector
BOOK, EOF = 0x0005, 0x000A
BOF, CONTINUE, SST = 0x0809, 0x003C, 0x00FC
LABEL_SST, NUMBER, RK, MULRK = 0x00FD, 0x0203, 0x027E, 0x00BD


def _workbook(raw: bytes) -> bytes:
    """The stream « Workbook » out of the file's sectors."""
    if raw[:8] != MAGIC:
        raise ValueError("not a former Excel workbook")
    size = 1 << struct.unpack_from("<H", raw, 30)[0]
    if size not in (512, 4096):
        raise ValueError("an unknown size of sector")
    first_dir, _, _, _, _, first_more, _ = struct.unpack_from("<7I", raw, 48)

    def sector(n: int) -> bytes:
        got = raw[(n + 1) * size:(n + 2) * size]
        if not got:
            raise ValueError("a sector is missing")
        return got.ljust(size, b"\0")

    tables, more, seen = list(struct.unpack_from("<109I", raw, 76)), first_more, 0
    while more < END and seen < len(raw) // size:
        *part, more = struct.unpack(f"<{size // 4}I", sector(more))
        tables += part
        seen += 1
    following: list[int] = []
    for n in tables:
        if n < END:
            following += struct.unpack(f"<{size // 4}I", sector(n))

    def chain(n: int) -> bytes:
        out = []
        while n < END:
            if n >= len(following) or len(out) > len(following):
                raise ValueError("a chain of sectors without an end")
            out.append(sector(n))
            n = following[n]
        return b"".join(out)

    folder = chain(first_dir)
    for at in range(0, len(folder), 128):
        name = folder[at:at + max(struct.unpack_from("<H", folder, at + 64)[0] - 2, 0)].decode("utf-16-le", "replace")
        if name == "Workbook":
            start, length = struct.unpack_from("<2I", folder, at + 116)
            if length < 4096:
                raise ValueError("a workbook too small to be read here")
            return chain(start)[:length]
    raise ValueError("no workbook of 1997 or later in it")


class _Pieces:
    """The table of texts, cut over several records; a text cut in two says again how its letters are written."""

    def __init__(self, pieces: list[bytes]) -> None:
        self.pieces, self.n, self.at = pieces, 0, 0

    def take(self, count: int) -> bytes:
        out = b""
        while count:
            left = self.pieces[self.n][self.at:self.at + count]
            out += left
            count -= len(left)
            self.at += len(left)
            if count:
                self.n, self.at = self.n + 1, 0
        return out

    def text(self) -> str:
        if self.at >= len(self.pieces[self.n]):
            self.n, self.at = self.n + 1, 0
        letters, flags = struct.unpack("<HB", self.take(3))
        runs = struct.unpack("<H", self.take(2))[0] if flags & 8 else 0
        extra = struct.unpack("<I", self.take(4))[0] if flags & 4 else 0
        wide, out = flags & 1, ""
        while letters:
            if self.at >= len(self.pieces[self.n]):
                self.n, self.at = self.n + 1, 0
                wide = self.take(1)[0] & 1
            fits = min(letters, (len(self.pieces[self.n]) - self.at) // (2 if wide else 1))
            if not fits:
                raise ValueError("a text cut in the middle of a letter")
            out += self.take(fits * (2 if wide else 1)).decode("utf-16-le" if wide else "latin-1", "replace")
            letters -= fits
        self.take(runs * 4 + extra)
        return out


def _rk(raw: int) -> float:
    if raw & 2:
        value = float((raw ^ 0x80000000) - 0x80000000 >> 2) if raw & 0x80000000 else float(raw >> 2)
    else:
        value = struct.unpack("<d", struct.pack("<II", 0, raw & 0xFFFFFFFC))[0]
    return value / 100 if raw & 1 else value


def read(raw: bytes) -> list[list[list[str | float]]]:
    """Each sheet's rows, an empty cell being ``""``. ValueError when the file is not one, or is broken."""
    try:
        return _read(_workbook(raw))
    except (struct.error, IndexError) as e:
        raise ValueError("a broken workbook") from e


def _read(book: bytes) -> list[list[list[str | float]]]:
    records, at = [], 0
    while at + 4 <= len(book):
        kind, length = struct.unpack_from("<HH", book, at)
        records.append((kind, book[at + 4:at + 4 + length]))
        at += 4 + length
    texts: list[str] = []
    sheets: list[dict[tuple[int, int], str | float]] = []
    inside = 0  # a chart kept in a sheet has a beginning and an end of its own
    for i, (kind, data) in enumerate(records):
        if kind == BOF:
            version, what = struct.unpack_from("<2H", data)
            if version != 0x0600:
                raise ValueError("a workbook older than 1997")
            inside += 1
            if inside == 1 and what != BOOK:
                sheets.append({})
        elif kind == EOF:
            inside -= 1
        elif kind == SST:
            pieces = [data[8:]]
            for after, more in records[i + 1:]:
                if after != CONTINUE:
                    break
                pieces.append(more)
            table = _Pieces(pieces)
            texts = [table.text() for _ in range(struct.unpack_from("<I", data, 4)[0])]
        elif inside == 1 and sheets and kind in (LABEL_SST, NUMBER, RK, MULRK):
            row, column = struct.unpack_from("<2H", data)
            if kind == LABEL_SST:
                sheets[-1][row, column] = texts[struct.unpack_from("<I", data, 6)[0]]
            elif kind == NUMBER:
                sheets[-1][row, column] = struct.unpack_from("<d", data, 6)[0]
            else:
                for n in range((len(data) - 6) // 6 if kind == MULRK else 1):
                    sheets[-1][row, column + n] = _rk(struct.unpack_from("<I", data, 6 + 6 * n)[0])
    return [_rows(cells) for cells in sheets]


def _rows(cells: dict[tuple[int, int], str | float]) -> list[list[str | float]]:
    if not cells:
        return []
    height, width = max(r for r, _ in cells) + 1, max(c for _, c in cells) + 1
    out: list[list[str | float]] = [[""] * width for _ in range(height)]
    for (row, column), value in cells.items():
        out[row][column] = value
    return out
