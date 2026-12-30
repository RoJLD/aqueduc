"""One reading of a listed site: its rules first, then one page at a time, slowly, each request written in a log.

``<HUB_DATA>/etl/web/<name>/``: ``log.jsonl`` (what was asked, what came, by what right) and ``state.json`` (what is
known of each page). The pages kept go to ``etl/files/<open|personal>/<sha256>``, their list to the feed ``web/<name>``.

What stops it is never gone round: no account, no cookie, no form, no other address, no other name. A refusal (401, 402,
403, 407, 418, 429, 451, 503, a challenge) ends the reading, and the site is left alone for the time it says, a
day at least.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, feed, page, robots
from .raw import FetchError
from .site import LOOPBACK, Site, clean

TIMEOUT = 60
ROBOTS_BYTES = 1024 * 1024
REFUSALS = (401, 402, 403, 407, 418, 429, 451, 503)
GONE = (404, 410)
MOVED = (301, 302, 303, 307, 308)
ROW = 3  # faults one after the other before the site is left alone
DAY = dt.timedelta(days=1)
LEAD = ("text/html", "application/xhtml+xml", "application/xml", "text/xml")  # read for their links, kept or not
STATE = 1


@dataclass(frozen=True)
class Answer:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)  # by small letters
    body: bytes | None = None  # None: of a type nobody wants, left unread


Ask = Callable[[str, dict[str, str], int, Callable[[str], bool]], Answer]


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def kind_of(headers: Mapping[str, str]) -> str:
    return headers.get("content-type", "").split(";")[0].strip().lower()


def http_ask(url: str, headers: dict[str, str], most: int, wanted: Callable[[str], bool]) -> Answer:
    """One GET, no redirection followed: where it leads is checked first. ``most``: bytes, no longer answer."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOOPBACK):
        raise FetchError("not https")
    handlers = [_Stay] if parts.scheme == "https" else [_Stay, urllib.request.ProxyHandler({})]
    req = urllib.request.Request(url, headers=headers)  # noqa: S310  checked above
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=TIMEOUT) as r:
            said = {k.lower(): v for k, v in r.headers.items()}
            if said.get("content-encoding", "identity") != "identity":
                raise FetchError("a compressed answer, which was not asked for")
            body = r.read(most + 1) if wanted(kind_of(said)) else None
            status = r.status
    except urllib.error.HTTPError as e:
        with e:
            return Answer(e.code, {k.lower(): v for k, v in e.headers.items()})
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        raise FetchError(type(getattr(e, "reason", e)).__name__) from None
    if body is not None and len(body) > most:
        raise FetchError(f"more than {most} bytes")
    return Answer(status, said, body)


class Stop(Exception):  # noqa: N818  the end of a reading, not always an error
    """No more is asked in this run; ``wait``: nor before that long."""

    def __init__(self, why: str, wait: dt.timedelta | None = None, fault: bool = True) -> None:
        super().__init__(why)
        self.wait, self.fault = wait, fault


def _wait(raw: str, now: dt.datetime) -> dt.timedelta:
    """What Retry-After says, in seconds or as a date; a day at least."""
    try:
        said = dt.timedelta(seconds=int(raw)) if raw.strip().isdigit() else email.utils.parsedate_to_datetime(raw) - now
        return min(max(said, DAY), 90 * DAY)
    except (ValueError, TypeError, OverflowError):
        return DAY


def _dated(raw: str, known: dt.datetime) -> dt.datetime:
    """When the page changed, as it says; when it was read, if it does not say or says a time to come."""
    try:
        at = email.utils.parsedate_to_datetime(raw)
        return at.astimezone(dt.UTC) if at.tzinfo and at <= known else known
    except (ValueError, TypeError, OverflowError):
        return known


class _Reading:
    def __init__(self, root: Path, site: Site, now: dt.datetime, ask: Ask, clock: Callable[[], dt.datetime],
                 sleep: Callable[[float], None], end: dt.datetime | None = None) -> None:
        self.root, self.site, self.now, self.clock, self.sleep, self._ask = root, site, now, clock, sleep, ask
        self.end = end
        self.run = now.strftime("%Y%m%dT%H%M%SZ")
        self.dir = root / feed.OWNER / "web" / site.name
        self.agent = f"{robots.AGENT}/{__version__}" + (f" ({site.contact})" if site.contact else "")
        self.pages, self.wait_until = self._load()
        self.rules, self.tdm = robots.Robots(), ()
        self.asked = self.new = self.bytes = self.faults = 0
        self.begun = False
        self.reached: set[str] = set()
        self.left: dict[str, str] = {}  # addresses not asked or not kept, and why

    def _load(self) -> tuple[dict[str, dict], str | None]:
        path = self.dir / "state.json"
        if not path.exists():
            return {}, None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw["v"] == STATE and all(isinstance(p, dict) for p in raw["pages"].values()):
                return raw["pages"], raw["wait_until"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        raise feed.SetupError(f"{path} cannot be read: it is left as it is")

    def save(self) -> None:
        feed.write_json(self.dir / "state.json", {"v": STATE, "wait_until": self.wait_until, "pages": self.pages})

    def log(self, **line: object) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(os.open(self.dir / "log.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a",
                  encoding="utf-8") as f:
            f.write(json.dumps({"at": feed.stamp(self.clock()), "run": self.run, **line}, ensure_ascii=False) + "\n")

    def ask(self, url: str, most: int, wanted: Callable[[str], bool], more: dict[str, str] | None = None) -> Answer:
        """One request, after its pause, written in the log whatever comes. A refusal is a Stop."""
        if self.begun:
            self.sleep(max(self.site.pause, self.rules.delay))
        self.begun = True
        try:
            head = {"User-Agent": self.agent, "Accept-Encoding": "identity", **(more or {})}
            got = self._ask(url, head, most, wanted)
        except FetchError as e:
            self.log(asked=url, fault=str(e))
            raise
        size = len(got.body or b"")
        self.bytes += size
        self.log(asked=url, status=got.status, type=kind_of(got.headers), bytes=size,
                 **({"sha256": hashlib.sha256(got.body).hexdigest()} if got.body else {}))
        if got.status in REFUSALS or got.headers.get("cf-mitigated"):
            raise Stop(f"the site refuses (HTTP {got.status})", _wait(got.headers.get("retry-after", ""), self.clock()))
        return got

    def _own(self, path: str) -> bytes | None:
        """A file at the site's root: its bytes, None when it has none. Anything unclear is a Stop."""
        url = self.site.origin + path
        try:
            for _ in range(5):
                got = self.ask(url, ROBOTS_BYTES, lambda kind: True)
                if got.status not in MOVED:
                    break
                url = clean(urllib.parse.urljoin(url, got.headers.get("location", ""))) or ""
                if not url.startswith(self.site.origin + "/"):
                    raise Stop(f"{path} is on another address: the site's rules cannot be read")
        except FetchError as e:
            raise Stop(f"{path} cannot be read ({e})") from None
        if 400 <= got.status < 500:
            return None
        if got.status != 200:
            raise Stop(f"{path} cannot be read (HTTP {got.status})")
        return got.body or b""

    def learn(self) -> None:
        """The site's rules, read again at each run before anything else."""
        self.rules = robots.parse((self._own("/robots.txt") or b"").decode("utf-8", "replace"))
        self.tdm = robots.tdmrep(self._own("/.well-known/tdmrep.json") or b"[]")

    def barred(self, url: str) -> str | None:
        """Why this address may not be asked, by the site file or by the site itself."""
        if why := self.site.outside(url):
            return why
        parts = urllib.parse.urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        if not self.rules.allows(path):
            return "robots.txt refuses it"
        if not self.site.mining:
            return self.rules.reserves(path) or robots.tdm_reserves(self.tdm, path)
        return None

    def _fresh(self, entry: dict) -> bool:
        if entry.get("sha256") and not self._place(entry["sha256"]).is_file():
            return False
        try:
            age = self.now - feed.instant(entry["checked"])
            return dt.timedelta(0) <= age < dt.timedelta(days=self.site.refresh_days)
        except (KeyError, ValueError, TypeError):
            return False

    def _place(self, sha: str) -> Path:
        return self.root / feed.OWNER / "files" / self.site.usage / sha

    def held(self) -> int:
        return sum(bool(p.get("sha256")) for p in self.pages.values())

    def walk(self) -> None:
        """From the first addresses, the nearest pages first."""
        queue, seen = deque(self.site.start), set(self.site.start)
        while queue:
            url = queue.popleft()
            self.reached.add(url)
            if why := self.barred(url):
                if why != "another address":
                    self.left[url] = why
                self.pages.pop(url, None)
                continue
            entry = self.pages.get(url, {})
            if not self._fresh(entry):
                entry = self.pages[url] = self._read(url, entry)
                self.save()
            if entry.get("why"):
                self.left[url] = entry["why"]
            for link in entry.get("links", []):
                if (to := clean(link)) and to not in seen:
                    seen.add(to)
                    queue.append(to)

    def _read(self, url: str, entry: dict) -> dict:
        room = self.site.max_mb * 1_000_000 - self.bytes
        if self.asked >= self.site.max_pages or room <= 0:
            raise Stop("the limit of this run is reached, the next one goes on", fault=False)
        if self.end and self.clock() >= self.end:
            raise Stop("the time of this pass is over, the next one goes on", fault=False)
        more, known = {}, (("If-None-Match", "etag"), ("If-Modified-Since", "modified"))
        if entry.get("sha256") and self._place(entry["sha256"]).is_file():
            more = {h: entry[k] for h, k in known if entry.get(k)}
        self.asked += 1
        try:
            got = self.ask(url, room, lambda kind: kind in LEAD or self.site.wants(kind), more)
        except FetchError as e:
            return self._fault(entry, str(e))
        if got.status >= 500:
            return self._fault(entry, f"HTTP {got.status}")
        self.faults = 0
        checked = {"checked": feed.stamp(self.clock())}
        if got.status == 304 and more:
            said = robots.of_answer(got.headers, {})
            why = said.forbids or (None if self.site.mining else said.reserves)
            if why:
                return {**checked, "links": entry.get("links", []), "why": why}
            return {**{k: v for k, v in entry.items() if k != "why"}, **checked}
        if got.status in MOVED:
            to = urllib.parse.urljoin(url, got.headers.get("location", ""))
            return {**checked, "links": [to], "why": "it leads elsewhere"}
        if got.status != 200:
            return {**checked, "why": "gone" if got.status in GONE else f"HTTP {got.status}"}
        return {**checked, **self._keep(url, got, entry)}

    def _fault(self, entry: dict, why: str) -> dict:
        """The page stays as it was, and is asked again at the next run."""
        self.faults += 1
        if self.faults >= ROW:
            raise Stop(f"{ROW} faults one after the other, the last: {why}")
        return {**{k: v for k, v in entry.items() if k != "checked"}, "why": why}

    def _keep(self, url: str, got: Answer, entry: dict) -> dict:
        """What is known of a page that answered, its file written when its site lets it be kept."""
        kind, body = kind_of(got.headers), got.body
        if body is None:
            return {"why": f"{kind or 'no type'}: not in keep"}
        found, metas, text = [], {}, ""
        if kind in LEAD:
            text = page.decode(body, got.headers.get("content-type", ""))
            if "html" in kind:
                top = page.tree(text)
                found, metas = page.links(top, url), page.metas(top)
            else:
                found = page.sitemap(text)
        said = robots.of_answer(got.headers, metas)
        near = [x for x in found if (to := clean(x)) and not self.site.outside(to)]
        out: dict = {"links": near if said.follow else []}
        why = said.forbids or (None if self.site.mining else said.reserves)
        if not why and page.PAID.search(text):
            why = "the page says that it is not free to read"
        if not why and not self.site.wants(kind):
            why = f"{kind}: not in keep"
        if not why and not entry.get("sha256") and self.held() >= self.site.max_pages:
            why = "max_pages are kept already"
        if why:
            return {**out, "why": why}
        sha, known = hashlib.sha256(body).hexdigest(), self.clock()
        self._write(sha, body)
        out.update(sha256=sha, size=len(body), type=kind, charset=got.headers.get("content-type", ""))
        for key, header in (("etag", "etag"), ("modified", "last-modified")):
            if got.headers.get(header):
                out[key] = got.headers[header]
        if entry.get("sha256") == sha:
            return {**out, "event": entry["event"], "known": entry["known"]}
        self.new += 1
        return {**out, "event": feed.stamp(_dated(out.get("modified", ""), known)), "known": feed.stamp(known)}

    def _write(self, sha: str, body: bytes) -> None:
        path = self._place(sha)
        if path.is_file():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{sha}.part")
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(body)
        os.replace(part, path)

    def _record(self, url: str, entry: dict) -> dict:
        """One page as the feed gives it. Its values are read in the kept file: a new selector asks for nothing."""
        ref, basis = f"web:{self.site.name}:{hashlib.sha256(url.encode()).hexdigest()[:16]}", self.site.said()
        out = {"record_id": f"{ref}@{entry['event']}", "entity_id": ref, "source_family": "web.page",
               "event_time": entry["event"], "available_time": entry["known"], "source": basis["source"],
               "usage": self.site.usage, "url": url, "type": entry["type"], "sha256": entry["sha256"],
               "size": entry["size"], "basis": basis["kind"],
               **{k: basis[k] for k in ("licence", "until", "conditions") if k in basis}}
        if "html" in entry["type"]:
            top = page.tree(page.decode(self._place(entry["sha256"]).read_bytes(), entry["charset"]))
            out["title"] = page.selector("title").value(top) or ""
            out.update(page.extract(top, self.site.fields, self.site.each, self.site.columns))
        return out

    def publish(self) -> int:
        records = [self._record(url, p) for url, p in self.pages.items()
                   if p.get("sha256") and self._place(p["sha256"]).is_file()]
        for usage in feed.USAGES:
            mine = records if usage == self.site.usage else []
            feed.write_feed(self.root, usage, self.site.topic, mine, self.clock())
        return len(records)


def withdraw(root: Path, site: Site, now: dt.datetime) -> None:
    """The right to read has ended: the apps are given nothing more. The kept files are the person's to delete."""
    for usage in feed.USAGES:
        feed.write_feed(root, usage, site.topic, [], now)


def run(root: Path, site: Site, now: dt.datetime, ask: Ask = http_ask,
        clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
        sleep: Callable[[float], None] = time.sleep, end: dt.datetime | None = None) -> dict:
    """One reading, and its report. ``fault`` in it: why the reading ended before its end. ``end``: no page after it."""
    if site.over(now.date()):
        withdraw(root, site, now)
        return {"site": site.name, "asked": 0, "kept": 0, "fault": f"the right to read it ended on "
                f"{site.basis['until']}: nothing is asked, its feed is emptied"}
    document = site.document_sha256()
    r = _Reading(root, site, now, ask, clock, sleep, end)
    if r.wait_until and now < feed.instant(r.wait_until):
        return {"site": site.name, "asked": 0, "kept": r.held(), "fault": f"it refused: not before {r.wait_until}"}
    r.wait_until = None
    r.log(begins=site.name, agent=r.agent, basis=site.said(), **({"document_sha256": document} if document else {}))
    report: dict = {"run": r.run, "site": site.name}
    try:
        r.learn()
        r.walk()
        r.pages = {url: p for url, p in r.pages.items() if url in r.reached}  # the others are linked no more
    except Stop as e:
        report["fault" if e.fault else "note"] = str(e)
        if e.wait:
            r.wait_until = feed.stamp(r.clock() + e.wait)
            report["not_before"] = r.wait_until
    r.save()
    report.update(asked=r.asked, new=r.new, kept=r.publish(), left=dict(Counter(r.left.values()).most_common()))
    r.log(ends=site.name, left=r.left, **{k: report[k] for k in ("fault", "note", "not_before") if k in report})
    return report


def preview(root: Path, site: Site, now: dt.datetime) -> dict:
    """What a run would do. Nothing is asked, nothing is written."""
    notes = ["robots.txt and the reservations on mining are read first, and may refuse all of it"]
    if site.over(now.date()):
        notes.append(f"its right to read ended on {site.basis['until']}: a run asks nothing and empties its feed")
    if not site.contact:
        notes.append("contact is not set: the site cannot write to whoever reads it")
    try:
        site.document_sha256()
    except feed.SetupError as e:
        notes.append(str(e))
    return {"site": site.name, "address": site.origin, "start": list(site.start), "follow": list(site.follow),
            "skip": list(site.skip), "keep": list(site.keep), "usage": site.usage, "basis": site.said(),
            "at_most": {"pages": site.max_pages, "megabytes": site.max_mb,
                        "minutes_of_pause": round(site.max_pages * site.pause / 60, 1)},
            "writes": [str(feed.feed_path(root, site.usage, site.topic)),
                       str(root / feed.OWNER / "files" / site.usage), str(root / feed.OWNER / "web" / site.name)],
            "notes": notes}
