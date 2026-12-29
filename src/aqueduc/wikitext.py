"""Pages written in Wikipedia's markup: their infobox and their tables, as names and cells of plain text."""

from __future__ import annotations

import html
import re

BOX = re.compile(r"\{\{\s*Infobox\b", re.I)
TABLE = re.compile(r"^[ \t:]*\{\|.*?^[ \t]*\|\}", re.M | re.S)
INNER = re.compile(r"\{\{([^{}]*)\}\}")
DOUBT = " (to be checked, says the page) "
LISTS = ("ubl", "unbulleted list", "plainlist", "flatlist", "hlist", "nowrap", "small", "nobold")
SPAN = re.compile(r"\b(col|row)span\s*=\s*[\"']?\s*(\d{1,3})", re.I)


def split(text: str, at: str = "|") -> list[str]:
    """The parts between bars, a bar inside a link or a template left alone."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(text):
        two = text[i:i + 2]
        if two in ("{{", "[["):
            depth, i = depth + 1, i + 2
        elif two in ("}}", "]]"):
            depth, i = max(depth - 1, 0), i + 2
        elif not depth and text.startswith(at, i):
            out.append(text[start:i])
            i += len(at)
            start = i
        else:
            i += 1
    return [*out, text[start:]]


def _is_number(text: str) -> bool:
    return bool(re.fullmatch(r"-?[\d.,]+", text))


def _converted(args: list[str]) -> str:
    """« 1435|-|1611|kg » is « 1435 kg; 1611 kg », « 5|ft|10|in » one length in feet."""
    args = [a.strip() for a in args if "=" not in a]
    if len(args) > 3 and args[1] == "ft" and args[3] == "in" and _is_number(args[0]) and _is_number(args[2]):
        return f"{float(args[0].replace(',', '')) + float(args[2].replace(',', '')) / 12:.4f} ft"
    if len(args) > 3 and args[1] in ("-", "–", "to", "and", "or", "by", "x") and _is_number(args[2]):
        return f"{args[0]} {args[3]}; {args[2]} {args[3]}"
    return f"{args[0]} {args[1]}" if len(args) > 1 else ""


def _template(m: re.Match) -> str:
    name, *args = m[1].split("|")
    name = " ".join(name.split()).lower()
    if name in ("convert", "cvt"):
        return f" {_converted(args)} "
    if name in ("unité", "nb", "nombre"):  # the French pages': « {{unité|124|cm³}} »
        return f" {' '.join(a.strip() for a in args[:2] if '=' not in a)} "
    if name.startswith("formatnum:"):
        return name.removeprefix("formatnum:")
    if name in ("2", "3") and not args:  # « cm{{3}} »
        return name
    if name in LISTS:
        return "; ".join(args)
    if name in ("verify source", "citation needed", "cn", "dubious", "failed verification"):
        return DOUBT
    return ""


def plain(text: str) -> str:
    """The words a reader sees, on one line; what stood on lines of its own is cut by semicolons."""
    text = re.sub(r"<!--.*?-->|<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", text, flags=re.S | re.I)
    text = re.sub(r"\[\[(?:File|Image):[^\[\]]*\]\]", "", text, flags=re.I)
    text = re.sub(r"\[\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]\]", r"\1", text)
    for _ in range(8):  # templates inside templates
        text, found = INNER.subn(_template, text)
        if not found:
            break
    text = re.sub(r"\[https?://\S+ ?([^\]]*)\]", r"\1", text)
    text = re.sub(r"<br\s*/?>|\n+\*?", "; ", text, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]*>|'{2,}", "", text))
    return re.sub(r"(?:\s*;)+\s*", "; ", " ".join(text.split())).strip("; ")


def infobox(page: str) -> dict[str, str]:
    """The first infobox: each name, and what is written for it, in the page's markup."""
    m = BOX.search(page)
    if not m:
        return {}
    depth, i = 0, m.start()
    while i < len(page):
        two = page[i:i + 2]
        if two in ("{{", "}}"):
            depth += 1 if two == "{{" else -1
            i += 2
            if not depth:
                break
        else:
            i += 1
    body = re.sub(r"<!--.*?-->", "", page[m.start() + 2:i - 2], flags=re.S)
    pairs = (part.split("=", 1) for part in split(body)[1:] if "=" in part)
    return {k.strip().lower(): v.strip() for k, v in pairs if v.strip()}


def _cells(line: str) -> list[tuple[str, int]]:
    """The cells written on one line, with how many columns each covers."""
    out = []
    for part in (p for bit in split(line[1:], "||") for p in split(bit, "!!")):
        bits = split(part)
        looks = bits[0] if len(bits) > 1 else ""
        # A bar cuts a cell's looks from its words; without looks it belongs to the words.
        span = next((int(n) for what, n in SPAN.findall(looks) if what.lower() == "col"), 1)
        body = "|".join(bits[1:]) if len(bits) > 1 and "=" in looks else part
        out.append((body.strip(), min(span, 50)))
    return out


def tables(page: str) -> list[list[list[str]]]:
    """The tables whose cells cover whole lines, as lines of cells in the page's markup; the others are left out."""
    out = []
    for m in TABLE.finditer(page):
        rows: list[list[str]] = []
        lines = m[0].strip().split("\n")[1:-1]
        row: list[str] = []
        spans: list[int] = []
        for line in lines:
            if line.startswith("|-"):
                rows.append(row)
                row, spans = [], []
            elif line.startswith("|+"):
                continue
            elif line[:1] in ("|", "!"):
                for cell, span in _cells(line):
                    row += [cell] * span
                    spans.append(span)
            elif row:  # the last cell goes on
                row[-spans[-1]:] = [f"{row[-1]}\n{line}"] * spans[-1]
        rows.append(row)
        if not any(what.lower() == "row" and int(n) > 1 for what, n in SPAN.findall(m[0])):
            out.append([r for r in rows if r])
    return out
