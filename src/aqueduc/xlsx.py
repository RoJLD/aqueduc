"""The cells of an Excel workbook (.xlsx), without a dependency: texts and numbers, nothing else."""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CHANGED = "{http://purl.org/dc/terms/}modified"
SHEET = re.compile(r"xl/worksheets/sheet(\d+)\.xml$")
MAX_BYTES = 64 * 1024 * 1024  # of one part, once unpacked


def _part(z: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    if name not in z.namelist():
        return None
    if z.getinfo(name).file_size > MAX_BYTES:
        raise ValueError("a workbook larger than expected")
    text = z.read(name).decode("utf-8-sig")  # as text, so that no other encoding can hide what is looked for below
    if "<!DOCTYPE" in text:  # an Excel workbook has none, and one can be made to fill the memory
        raise ValueError("not an Excel workbook")
    return ElementTree.fromstring(text)  # noqa: S314 - without a DOCTYPE there is no entity to abuse


def _column(cell: str) -> int:
    n = 0
    for c in re.match(r"[A-Z]{1,3}", cell)[0]:
        n = n * 26 + ord(c) - 64
    return n - 1


def _text(at: ElementTree.Element | None) -> str:
    return "" if at is None else "".join(t.text or "" for t in at.iter(f"{NS}t"))


def read(raw: bytes) -> tuple[list[list[list[str]]], str | None]:
    """The sheets, as lines of texts, in the order of their files, and when the workbook was last changed."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            shared = _part(z, "xl/sharedStrings.xml")
            texts = [] if shared is None else [_text(s) for s in shared.iter(f"{NS}si")]
            names = sorted((int(m[1]), n) for n in z.namelist() if (m := SHEET.match(n)))
            sheets = [_lines(_part(z, n), texts) for _, n in names]
            about = _part(z, "docProps/core.xml")
            return sheets, None if about is None else about.findtext(CHANGED)
    except (zipfile.BadZipFile, ElementTree.ParseError, LookupError, TypeError, NotImplementedError) as e:
        raise ValueError("a broken workbook") from e


def _lines(sheet: ElementTree.Element, texts: list[str]) -> list[list[str]]:
    out = []
    for row in sheet.iter(f"{NS}row"):
        line: list[str] = []
        for c in row.iter(f"{NS}c"):
            at = _column(c.get("r"))
            got = c.findtext(f"{NS}v") or ""
            if c.get("t") == "s":
                got = texts[int(got)]
            elif c.get("t") == "inlineStr":
                got = _text(c.find(f"{NS}is"))
            line += [""] * (at + 1 - len(line))
            line[at] = got
        out.append(line)
    return out
