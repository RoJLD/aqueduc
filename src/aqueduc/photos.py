"""Freely licensed photos, by category of Wikimedia Commons: who took each one, under which licence, and where it is.

``photos/commons`` holds one record a photo, for the categories a fiche names. The photo itself is not downloaded: a
record has its page, its address and that of a smaller copy. What is known of each category is kept in
``<HUB_DATA>/etl/photos.json``.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
from collections.abc import Sequence
from pathlib import Path

from . import feed, lists
from .raw import FetchError
from .sources.base import instant_of, week

TOPIC = "photos/commons"
API = "https://commons.wikimedia.org/w/api.php"
SOURCE = "Wikimedia Commons"
STATE, PREFIX = "photos", "commons:"
MAX_CATEGORIES = 50
PAGE, MAX_PHOTOS = 50, 500
WIDTH = 1280  # pixels, of the smaller copy: a size Commons keeps ready
PAUSE = 5.0  # seconds
LONG = 500  # characters
TYPES = ("image/jpeg", "image/png")
# Free for any use, once the author and the licence are quoted. The other licences are left out, not judged.
FREE = re.compile(r"CC BY(?:-SA)? \d\.\d(?: [a-z]{2,8})?|CC0|Public domain", re.I)
DEED = re.compile(r"(?:https?:)?//(?:www\.)?creativecommons\.org/((?:licenses|publicdomain)/[a-z0-9./-]{1,60})", re.I)
NAME = re.compile(r"[^\[\]{}|#<>\x00-\x1f_:]{1,200}")


def wrong(category: str) -> str | None:
    if NAME.fullmatch(category) and category == category.strip():
        return None
    return (f"photos: {category!r} is not a category of Commons, such as Ford Mondeo Mk III "
            "(its title, with spaces and without « Category: »)")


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

    TOPIC, USAGE, SOURCE = TOPIC, "open", SOURCE

    def __init__(self, category: str) -> None:
        self.category, self.NAME = category, f"{PREFIX}{category}"

    def edition(self, web, now: dt.datetime) -> str:
        return week(now)

    def still(self, record: dict, now: dt.datetime) -> bool:
        return True

    def _url(self, after: dict) -> str:
        return f"{API}?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2, "maxlag": 5,
            "generator": "categorymembers", "gcmtitle": f"Category:{self.category}", "gcmtype": "file",
            "gcmlimit": PAGE, "prop": "imageinfo", "iiprop": "timestamp|url|size|mime|sha1|extmetadata",
            "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|ImageDescription|DateTimeOriginal",
            "iiurlwidth": WIDTH, **after})

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        rows: dict[str, dict] = {}
        after: dict = {}
        for _ in range(MAX_PHOTOS // PAGE):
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
        """A photo that may be used freely and says by whom it is, or None."""
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        licence, author = _text(meta, "LicenseShortName"), _text(meta, "Artist")
        if info.get("mime") not in TYPES or not FREE.fullmatch(licence) or not author:
            return None
        event, title = feed.stamp(instant_of(info["timestamp"])), page["title"].removeprefix("File:")
        entity = f"{self.NAME}:{info['sha1']}"
        return {"record_id": f"{entity}@{event}", "entity_id": entity, "source_family": "photo", "event_time": event,
                "available_time": feed.stamp(known), "source": SOURCE, "usage": self.USAGE, "ref": self.NAME,
                "category": self.category, "title": title, "author": author, "licence": licence,
                "licence_url": _deed(meta),
                "description": _text(meta, "ImageDescription") or None,
                "taken": _text(meta, "DateTimeOriginal") or None, "url": info["descriptionurl"], "file": info["url"],
                "width": info["width"], "height": info["height"], "sha1": info["sha1"],
                "small": info.get("thumburl") or info["url"]}


def run(root: Path, web, now: dt.datetime, categories: Sequence[str]) -> dict:
    """Each category checked once, and the feed written. One that fails leaves the others as they are."""
    state, kept, report, records = lists.known(root, STATE), {}, {}, []
    sources = [Category(c) for c in categories[:MAX_CATEGORIES]]
    web.refs([s.NAME for s in sources])
    for s in sources:
        rows, kept[s.NAME], report[s.category] = lists.one(s, root, web, now, state.get(s.NAME, {}))
        records += rows
    for usage in feed.USAGES:
        feed.write_feed(root, usage, TOPIC, records if usage == "open" else [], now)
    lists.remember(root, STATE, kept)
    return {"run": web.run, "topic": TOPIC, "categories": report}


def failed(report: dict) -> bool:
    return any("fault" in said for said in report["categories"].values())


def replay(web, now: dt.datetime, names: Sequence[str]) -> dict:
    return lists.replay(web, now, list(names), [Category(n.removeprefix(PREFIX)) for n in names])
