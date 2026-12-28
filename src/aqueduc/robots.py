"""What a site says to programs: its robots.txt (RFC 9309), and its reservations on text and data mining.

A reservation is any of these: TDMRep (``/.well-known/tdmrep.json``, a header, a page's ``meta``), ``Content-Signal``,
``Content-Usage``, ``noai``. When two of them differ, the stricter one counts.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass

AGENT = "aqueduc"
SAFE = "/?&=;:@!$'()*+,~%"
FORBIDS = ("none", "noindex", "noarchive")
NO_AI = ("noai", "noimageai")


def fold(path: str) -> str:
    """One writing for a path, whatever was percent-encoded in it."""
    return urllib.parse.quote(urllib.parse.unquote(path), safe=SAFE)


def matches(pattern: str, path: str) -> bool:
    """``*`` is any run of characters, a last ``$`` the end. Read part by part: a hostile pattern costs nothing."""
    end = pattern.endswith("$")
    first, *rest = (pattern[:-1] if end else pattern).split("*")
    if not path.startswith(first):
        return False
    at = len(first)
    if not rest:
        return not end or at == len(path)
    for part in rest[:-1]:
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    last = rest[-1]
    return path.endswith(last) and len(path) - len(last) >= at if end else path.find(last, at) >= 0


def _refuses_ai(preferences: str) -> str | None:
    """The first use on AI that ``ai-train=no, search=yes`` or ``train-ai=n`` refuses."""
    for one in preferences.split(","):
        use, _, answer = (x.strip().lower() for x in one.partition("="))
        if "ai" in use.split("-") and answer.split(";")[0].strip() in ("n", "no", "?0"):
            return f"{use}={answer}"
    return None


@dataclass(frozen=True)
class Robots:
    rules: tuple[tuple[bool, str], ...] = ()
    delay: float = 0.0
    signals: tuple[tuple[str, str], ...] = ()  # a pattern of paths, and what is refused there

    def allows(self, path: str) -> bool:
        """The longest rule that matches; allowed when two are as long, or none matches."""
        path = fold(path)
        return max(((len(p), yes) for yes, p in self.rules if matches(p, path)), default=(0, True))[1]

    def reserves(self, path: str) -> str | None:
        path = fold(path)
        return next((f"robots.txt: {what}" for p, what in self.signals if matches(p, path)), None)


def _groups(text: str) -> list[tuple[set[str], list[tuple[str, str]]]]:
    groups: list[tuple[set[str], list[tuple[str, str]]]] = []
    naming = False
    for line in text.removeprefix("\ufeff").splitlines():
        key, colon, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not colon or key == "sitemap":
            continue
        if key == "user-agent":
            if not naming:
                groups.append((set(), []))
            groups[-1][0].add(value.split("/")[0].strip().lower())
        elif groups:
            groups[-1][1].append((key, value))
        naming = key == "user-agent"
    return groups


def parse(text: str) -> Robots:
    """The groups that name this program, else those for all. What is reserved for all is reserved for it too."""
    groups = _groups(text)
    mine = [lines for names, lines in groups if AGENT in names]
    every = [lines for names, lines in groups if "*" in names]
    rules, delay, signals = [], 0.0, []
    for key, value in (x for lines in mine or every for x in lines):
        if key in ("allow", "disallow") and value:
            rules.append((key == "allow", fold(value)))
        elif key == "crawl-delay":
            try:
                delay = max(delay, min(float(value), 86400.0))
            except ValueError:
                continue
    for key, value in (x for lines in [*mine, *every] for x in lines):
        if key in ("content-signal", "content-usage"):
            where, _, uses = value.partition(" ") if value.startswith("/") else ("/", "", value)
            if what := _refuses_ai(uses):
                signals.append((fold(where), what))
    return Robots(tuple(rules), delay, tuple(signals))


def tdmrep(raw: bytes) -> tuple[tuple[str, bool], ...]:
    """The paths and whether they are reserved. A file that is not one, such as a page that says « not found »: none."""
    try:
        rules = json.loads(raw)
        return tuple((fold(r["location"]), str(r["tdm-reservation"]) == "1") for r in rules
                     if isinstance(r, dict) and isinstance(r.get("location"), str) and "tdm-reservation" in r)
    except (ValueError, TypeError, RecursionError):
        return ()


def tdm_reserves(rules: tuple[tuple[str, bool], ...], path: str) -> str | None:
    path = fold(path)
    return "tdmrep.json reserves it" if any(yes and matches(p, path) for p, yes in rules) else None


def _directives(raw: str) -> set[str]:
    """``X-Robots-Tag``'s words for every program or for this one: ``otherbot: noindex`` is not for us."""
    words: set[str] = set()
    named = None
    for part in raw.lower().split(","):
        head, colon, rest = part.partition(":")
        if colon and head.strip() not in ("unavailable_after", "max-snippet", "max-image-preview", "max-video-preview"):
            named, part = head.strip(), rest
        if named in (None, "*", AGENT):
            words.add(part.strip())
    return words


@dataclass(frozen=True)
class Said:
    """What one answer says of itself."""

    reserves: str | None
    forbids: str | None  # not to be kept, whatever the agreement on mining
    follow: bool


def of_answer(headers: Mapping[str, str], metas: Mapping[str, str]) -> Said:
    """``headers`` and ``metas`` by small letters."""
    words = _directives(headers.get("x-robots-tag", ""))
    for name in ("robots", AGENT):
        words |= {re.sub(r"\s", "", w) for w in metas.get(name, "").lower().split(",")}
    reserves = None
    if "1" in (headers.get("tdm-reservation", "").strip(), metas.get("tdm-reservation", "").strip()):
        reserves = "tdm-reservation: 1"
    elif what := _refuses_ai(headers.get("content-usage", "")) or _refuses_ai(headers.get("content-signal", "")):
        reserves = what
    elif found := words & set(NO_AI):
        reserves = sorted(found)[0]
    forbids = next((w for w in FORBIDS if w in words), None)
    return Said(reserves, forbids, not words & {"nofollow", "none"})
