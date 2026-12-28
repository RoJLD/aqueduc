"""A web page read without a dependency: its links, what it says of itself, and the values a site file asks for.

A selector is a small part of CSS: ``table.specs tr``, ``#main h1``, ``a[rel=license]``, ``td:nth-child(2)``; a last
``@href`` takes an attribute instead of the text.
"""

from __future__ import annotations

import html
import re
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

MAX_ROWS = 5000
VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())
INLINE = frozenset("a abbr b bdi cite code em font i mark q s small span strong sub sup u var wbr".split())
HIDDEN = frozenset(("script", "style", "template", "noscript"))
# A start tag that ends those before it, and the elements where that stops.
ENDS = {"li": ({"li"}, {"ul", "ol"}), "td": ({"td", "th"}, {"tr", "table"}), "th": ({"td", "th"}, {"tr", "table"}),
        "tr": ({"tr"}, {"table"}), "tbody": ({"thead", "tbody"}, {"table"}), "tfoot": ({"thead", "tbody"}, {"table"}),
        "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}), "option": ({"option"}, {"select"}),
        "p": ({"p"}, {"div", "td", "th", "li", "section", "article", "body"})}
PART = re.compile(r"\.(?P<class>[\w-]+)|#(?P<id>[\w-]+)|:nth-child\((?P<nth>[1-9]\d{0,3})\)"
                  r"|\[(?P<attr>[\w-]+)(?:=(?P<q>[\"']?)(?P<value>[^\]\"']*)(?P=q))?\]")
TAG = re.compile(r"[a-zA-Z][\w-]*|\*")
PAID = re.compile(r'"isAccessibleForFree"\s*:\s*"?false', re.IGNORECASE)


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, str]
    parent: Node | None
    inside: list[Node | str] = field(default_factory=list)
    place: int = 0  # among its parent's elements, from 1

    def walk(self) -> Iterator[Node]:
        """Itself then all it holds, in the page's order."""
        left: list[Node] = [self]
        while left:
            node = left.pop()
            yield node
            left += [n for n in reversed(node.inside) if isinstance(n, Node)]

    def text(self) -> str:
        out: list[str] = []
        left: list[Node | str] = [self]
        while left:
            one = left.pop()
            if isinstance(one, str):
                out.append(one)
            elif one.tag not in HIDDEN:
                gap = [] if one.tag in INLINE else [" "]
                left += [*gap, *reversed(one.inside), *gap]
        return " ".join("".join(out).split())


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = self.at = Node("", {}, None)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ENDS:
            ended, stop = ENDS[tag]
            node = self.at
            while node.parent and node.tag not in stop:
                if node.tag in ended:
                    self.at = node.parent
                    if tag not in ("tbody", "tfoot"):
                        break
                node = node.parent
        place = 1 + sum(isinstance(n, Node) for n in self.at.inside)
        node = Node(tag, {k: v or "" for k, v in reversed(attrs)}, self.at, place=place)
        self.at.inside.append(node)
        if tag not in VOID:
            self.at = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        node = self.at
        while node.parent:
            if node.tag == tag:
                self.at = node.parent
                return
            node = node.parent

    def handle_data(self, data: str) -> None:
        self.at.inside.append(data)


def decode(body: bytes, content_type: str) -> str:
    """By the header's charset, else the page's own, else UTF-8."""
    said = re.search(r"charset=[\"']?([\w-]+)", content_type, re.IGNORECASE)
    own = re.search(rb"<meta[^>]{0,200}charset=[\"']?([\w-]+)", body[:4096], re.IGNORECASE)
    name = said.group(1) if said else own.group(1).decode() if own else "utf-8"
    try:
        return body.decode(name, "replace").removeprefix("\ufeff")
    except LookupError:
        return body.decode("utf-8", "replace")


def tree(text: str) -> Node:
    reader = _Tree()
    reader.feed(text)
    reader.close()
    return reader.root


@dataclass(frozen=True)
class Step:
    tag: str | None
    parts: tuple[tuple[str, str, str | None], ...]

    def fits(self, node: Node) -> bool:
        if not node.tag or self.tag not in (None, node.tag):
            return False
        for kind, name, value in self.parts:
            if kind == "nth":
                good = node.place == int(name)
            elif kind == "class":
                good = name in node.attrs.get("class", "").split()
            elif kind == "id":
                good = node.attrs.get("id") == name
            else:
                good = name in node.attrs and value in (None, node.attrs[name])
            if not good:
                return False
        return True


@dataclass(frozen=True)
class Selector:
    steps: tuple[Step, ...]
    attr: str | None = None

    def all(self, top: Node) -> Iterator[Node]:
        """What it finds inside ``top``; ``top`` itself when it has no step."""
        if not self.steps:
            yield top
            return
        for node in top.walk():
            if node is top or not self.steps[-1].fits(node):
                continue
            left, above = list(self.steps[:-1]), node.parent
            while left and above is not None:
                if left[-1].fits(above):
                    left.pop()
                if above is top:
                    break
                above = above.parent
            if not left:
                yield node

    def value(self, top: Node) -> str | None:
        """The first one's text or attribute; None when there is none: a value is never guessed."""
        node = next(self.all(top), None)
        if node is None:
            return None
        return (node.attrs.get(self.attr, "").strip() if self.attr else node.text()) or None


def selector(raw: str) -> Selector:
    """ValueError when it is not one this version reads."""
    words, attr = raw.split(), None
    if words and words[-1].startswith("@"):
        attr = words.pop()[1:].lower()
        if not re.fullmatch(r"[a-z][\w-]*", attr):
            raise ValueError(f"not an attribute: @{attr}")
    if not words and not attr:
        raise ValueError("an empty selector")
    steps = []
    for word in words:
        head = TAG.match(word)
        at, parts = head.end() if head else 0, []
        while m := PART.match(word, at):
            kind = next(k for k in ("class", "id", "attr", "nth") if m[k])
            parts.append((kind, m[kind].lower() if kind == "attr" else m[kind], m["value"]))
            at = m.end()
        if at < len(word):
            raise ValueError(f"not read here: {word!r} (tag, .class, #id, [attribute=value], :nth-child(n))")
        steps.append(Step(None if not head or head[0] == "*" else head[0].lower(), tuple(parts)))
    return Selector(tuple(steps), attr)


def metas(top: Node) -> dict[str, str]:
    """Several of one name are read together."""
    out: dict[str, str] = {}
    for node in top.walk():
        if node.tag == "meta" and (name := node.attrs.get("name", "").strip().lower()):
            out[name] = ",".join(x for x in (out.get(name), node.attrs.get("content", "")) if x)
    return out


def links(top: Node, url: str) -> list[str]:
    """Where the page leads, each once, without what it marks ``nofollow``."""
    base = next((n.attrs["href"] for n in top.walk() if n.tag == "base" and n.attrs.get("href")), "")
    out = []
    for node in top.walk():
        if node.tag in ("a", "area") and "href" in node.attrs and "nofollow" not in node.attrs.get("rel", "").split():
            try:
                out.append(urllib.parse.urljoin(urllib.parse.urljoin(url, base), node.attrs["href"].strip()))
            except ValueError:
                continue
    return list(dict.fromkeys(out))


def sitemap(text: str) -> list[str]:
    return [html.unescape(x.strip()) for x in re.findall(r"<loc>([^<]{1,2000})</loc>", text)]


def extract(top: Node, fields: dict[str, Selector], each: Selector | None, columns: dict[str, Selector]) -> dict:
    """``fields``: one value a page. ``rows``: one line for each ``each``, without those where nothing was found."""
    out: dict = {}
    if fields:
        out["fields"] = {name: s.value(top) for name, s in fields.items()}
    if each:
        rows = []
        for node in each.all(top):
            row = {name: s.value(node) for name, s in columns.items()}
            if any(v is not None for v in row.values()):
                rows.append(row)
            if len(rows) >= MAX_ROWS:
                out["rows_cut"] = True
                break
        out["rows"] = rows
    return out
