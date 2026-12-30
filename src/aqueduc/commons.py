"""Freely licensed files, by category of Wikimedia Commons: who made each one, under which licence, and where it is.

Four kinds, each with its feed: ``photos/commons``, ``sons/commons`` (sounds and music), ``videos/commons`` and
``documents/commons`` (PDF). One record a file, for the categories a fiche names and those the apps want. The file
itself is not downloaded: a record has its page and its address. What is known of each category is kept in
``<HUB_DATA>/etl/<kind>.json``.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from . import feed, lists
from .raw import FetchError
from .sources.base import instant_of, week

API = "https://commons.wikimedia.org/w/api.php"
SOURCE = "Wikimedia Commons"
MAX_CATEGORIES = 50
PAGE, MAX_FILES = 50, 500
WIDTH = 1280  # pixels, of the smaller copy: a size Commons keeps ready
PAUSE = 5.0  # seconds
LONG = 500  # characters
# Free for any use, once the author and the licence are quoted. The other licences are left out, not judged.
FREE = re.compile(r"CC BY(?:-SA)? \d\.\d(?: [a-z]{2,8})?|CC0|Public domain", re.I)
DEED = re.compile(r"(?:https?:)?//(?:www\.)?creativecommons\.org/((?:licenses|publicdomain)/[a-z0-9./-]{1,60})", re.I)
NAME = re.compile(r"[^\[\]{}|#<>\x00-\x1f_:]{1,200}")
WANT = "commons:"  # how an app names a category, whatever the kind: the topic says which
OLD = ("Public domain: its page says why. For music, the work and its recording each have their own rights, "
       "and a country may protect longer")


@dataclass(frozen=True)
class Kind:
    name: str  # its key in a fiche, and its state's file
    topic: str
    prefix: str  # of its categories, in the feed and the raw copies
    family: str
    media: tuple[str, ...]  # what Commons calls it: an Ogg file is a sound or a video, by this alone
    types: tuple[str, ...]


PHOTOS = Kind("photos", "photos/commons", "commons:", "photo", ("BITMAP",), ("image/jpeg", "image/png"))
SOUNDS = Kind("sounds", "sons/commons", "commons-sounds:", "sound", ("AUDIO",),
              ("application/ogg", "audio/ogg", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/flac", "audio/x-flac",
               "audio/webm"))
VIDEOS = Kind("videos", "videos/commons", "commons-videos:", "video", ("VIDEO",),
              ("application/ogg", "video/ogg", "video/webm", "video/mpeg", "video/mp4"))
DOCUMENTS = Kind("documents", "documents/commons", "commons-documents:", "document", ("OFFICE",),
                 ("application/pdf",))
KINDS = (PHOTOS, SOUNDS, VIDEOS, DOCUMENTS)


def wrong(category: str, kind: Kind = PHOTOS) -> str | None:
    if NAME.fullmatch(category) and category == category.strip():
        return None
    return (f"{kind.name}: {category!r} is not a category of Commons, such as Ford Mondeo Mk III "
            "(its title, with spaces and without « Category: »)")


def category_of(ref: str) -> str | None:
    """The category an app wants: its spaces are ``_``, any other sign a reference cannot hold ``=XX`` in UTF-8."""
    if not ref.startswith(WANT):
        return None
    coded = ref.removeprefix(WANT).replace("_", " ").encode()
    try:
        name = re.sub(rb"=([0-9A-F]{2})", lambda m: bytes([int(m[1], 16)]), coded).decode()
    except UnicodeDecodeError:
        return None
    return None if wrong(name) else name


def wanted(root: Path, kind: Kind) -> tuple[list[str], dict[str, str]]:
    """The categories the apps want, and why some are not read."""
    refs, bad = feed.read_wants(root, kind.topic)
    faults = {f"wants of {app}": why for app, why in bad.items()}
    names = {ref: category_of(ref) for ref in refs}
    faults.update({ref: "not a category of Commons, such as commons:Ford_Mondeo_Mk_III"
                   for ref, name in names.items() if name is None})
    return sorted({n for n in names.values() if n}), faults


def _text(meta: dict, key: str) -> str:
    """A value of the photo's page, written there in HTML, as one line of text."""
    raw = (meta.get(key) or {}).get("value")
    plain = html.unescape(re.sub(r"<[^>]*>", " ", raw)) if isinstance(raw, str) else ""
    return " ".join(plain.split())[:LONG]


def _deed(meta: dict) -> str | None:
    """The licence's own page, or None. Anyone may write this value: no other site and no other scheme goes through."""
    found = DEED.fullmatch(_text(meta, "LicenseUrl"))
    return f"https://creativecommons.org/{found[1]}" if found else None


class Category:
    """One category, read whole once a week as a list is (lists.py). Its subcategories are not followed."""

    USAGE, SOURCE = "open", SOURCE

    def __init__(self, category: str, kind: Kind = PHOTOS) -> None:
        self.category, self.kind, self.TOPIC, self.NAME = category, kind, kind.topic, f"{kind.prefix}{category}"

    def edition(self, web, now: dt.datetime) -> str:
        return week(now)

    def still(self, record: dict, now: dt.datetime) -> bool:
        return True

    def _url(self, after: dict) -> str:
        return f"{API}?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2, "maxlag": 5,
            "generator": "categorymembers", "gcmtitle": f"Category:{self.category}", "gcmtype": "file",
            "gcmlimit": PAGE, "prop": "imageinfo", "iiprop": "timestamp|url|size|mime|mediatype|sha1|extmetadata",
            "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|ImageDescription|DateTimeOriginal",
            "iiurlwidth": WIDTH, **after})

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        rows: dict[str, dict] = {}
        after: dict = {}
        for _ in range(MAX_FILES // PAGE):
            body, known = web.get(self._url(after), pause=PAUSE)
            got = json.loads(body)
            if "error" in got:
                raise FetchError(f"commons.wikimedia.org: {str(got['error'].get('code'))[:40]}", stop=True)
            for page in got.get("query", {}).get("pages", ()):
                if r := self._record(page, known):
                    rows[r["record_id"]] = r
            after = got.get("continue") or {}
            if not after:
                break
        return list(rows.values())

    def _record(self, page: dict, known: dt.datetime) -> dict | None:
        """A file of this kind that may be used freely and says by whom it is, or None."""
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        licence, author = _text(meta, "LicenseShortName"), _text(meta, "Artist")
        ours = info.get("mime") in self.kind.types and info.get("mediatype") in self.kind.media
        if not ours or not FREE.fullmatch(licence) or not author:
            return None
        event, title = feed.stamp(instant_of(info["timestamp"])), page["title"].removeprefix("File:")
        entity = f"{self.NAME}:{info['sha1']}"
        out = {"record_id": f"{entity}@{event}", "entity_id": entity, "source_family": self.kind.family,
                "event_time": event, "available_time": feed.stamp(known), "source": SOURCE,
                "usage": self.USAGE, "ref": self.NAME, "category": self.category,
                "title": title, "author": author, "licence": licence,
                "licence_url": _deed(meta),
                "description": _text(meta, "ImageDescription") or None,
                "taken": _text(meta, "DateTimeOriginal") or None, "url": info["descriptionurl"], "file": info["url"],
                "type": info["mime"], "bytes": info.get("size"), "sha1": info["sha1"]}
        if self.kind is not SOUNDS:
            out.update(width=info.get("width"), height=info.get("height"))
        if self.kind is PHOTOS:
            return {**out, "small": info.get("thumburl") or info["url"]}
        if self.kind in (SOUNDS, VIDEOS):
            out["seconds"] = info.get("duration")
            if licence.lower() == "public domain":
                out["note"] = OLD
        else:
            out["pages"] = info.get("pagecount")
        if self.kind is not SOUNDS:
            out["still"] = info.get("thumburl")  # one image of the video, or the first page
        return out


def run(root: Path, web, now: dt.datetime, categories: Sequence[str], kind: Kind = PHOTOS, *,
        apps: bool = False) -> dict:
    """Each category checked once, and the feed written. One that fails leaves the others as they are."""
    asked, faults = wanted(root, kind) if apps else ([], {})
    names = list(dict.fromkeys([*categories, *asked]))
    faults.update(dict.fromkeys(names[MAX_CATEGORIES:], f"more than {MAX_CATEGORIES} categories"))
    state, kept, report, records = lists.known(root, kind.name), {}, {}, []
    sources = [Category(c, kind) for c in names[:MAX_CATEGORIES]]
    web.refs([s.NAME for s in sources])
    for s in sources:
        rows, kept[s.NAME], report[s.category] = lists.one(s, root, web, now, state.get(s.NAME, {}))
        records += rows
    for usage in feed.USAGES:
        feed.write_feed(root, usage, kind.topic, records if usage == "open" else [], now)
    lists.remember(root, kind.name, kept)
    return {"run": web.run, "topic": kind.topic, "faults": dict(sorted(faults.items())), "categories": report}


def failed(report: dict) -> bool:
    return bool(report["faults"]) or any("fault" in said for said in report["categories"].values())


def kind_of(name: str) -> Kind | None:
    """The kind of a category's name in a run's raw copies."""
    return next((k for k in KINDS if name.startswith(k.prefix)), None)


def replay(web, now: dt.datetime, names: Sequence[str]) -> dict:
    sources = [Category(n.removeprefix(k.prefix), k) for n in names if (k := kind_of(n))]
    return lists.replay(web, now, list(names), sources)
