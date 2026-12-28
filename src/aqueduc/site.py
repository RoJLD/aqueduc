"""The sites that may be read: one TOML file each, ``<HUB_DATA>/etl/sites/<name>.toml``. A site without one is refused.

    site = 1
    name = "my-docs"                     # the file's own name
    start = ["https://docs.example/guide/"]
    follow = ["/guide/"]                 # the only paths read, all of one address
    keep = ["html", "pdf"]
    usage = "personal"                   # or "open"

    [basis]                              # by what right: without it, nothing is asked
    kind = "agreement"                   # or "open-licence", "own-content"
    source = "Example Publishing"
    what = "the guide, for one person's own use"
    given_by = "..."
    given_on = 2026-12-01
    until = 2027-12-01
    document = "/full/path/of/the/written/agreement.pdf"

It holds no key: a site that asks for one is not read.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import tomllib
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from .feed import OWNER, USAGES, SetupError
from .page import Selector, selector

VERSION = 1
MAX_BYTES = 256 * 1024
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LOOPBACK = ("127.0.0.1", "localhost", "::1")  # a site tried on one's own computer; http is accepted there alone
TYPES = {"html": ("text/html", "application/xhtml+xml"), "pdf": ("application/pdf",),
         "json": ("application/json",), "csv": ("text/csv",), "xml": ("application/xml", "text/xml"),
         "text": ("text/plain", "text/markdown", "application/yaml", "text/yaml", "text/x-yaml"),
         "image": ("image/png", "image/jpeg", "image/webp", "image/svg+xml", "image/gif", "image/tiff")}
KEYS = ("site", "name", "start", "follow", "skip", "keep", "usage", "queries", "pause", "max_pages", "max_mb",
        "refresh_days", "contact", "basis", "fields", "rows")
NEEDS = {"open-licence": ("source", "what", "licence", "proof", "read_on"),
         "own-content": ("source", "what"),
         "agreement": ("source", "what", "given_by", "given_on", "until", "document")}
MAY = ("kind", "licence", "until", "conditions")
DATES = ("read_on", "given_on", "until")
# name: least, most, when nothing is said. An agreement says its own limits: max_pages and max_mb are then asked for.
LIMITS = {"pause": (2, 3600, 5), "max_pages": (1, 5000, 100), "max_mb": (1, 5000, 100), "refresh_days": (1, 365, 7)}


@dataclass(frozen=True)
class Site:
    name: str
    origin: str
    start: tuple[str, ...]
    follow: tuple[str, ...]
    keep: tuple[str, ...]
    usage: str
    basis: dict
    pause: float
    max_pages: int
    max_mb: int
    refresh_days: int
    skip: tuple[str, ...] = ()
    queries: bool = False
    contact: str = ""
    fields: dict[str, Selector] = field(default_factory=dict)
    each: Selector | None = None
    columns: dict[str, Selector] = field(default_factory=dict)

    @property
    def topic(self) -> str:
        return f"web/{self.name}"

    @property
    def mining(self) -> bool:
        """An agreement that says it covers text and data mining lifts the publisher's own reservation of it."""
        return self.basis.get("mining", False)

    def over(self, day: dt.date) -> bool:
        return "until" in self.basis and day > self.basis["until"]

    def wants(self, content_type: str) -> bool:
        return any(content_type in TYPES[k] for k in self.keep)

    def outside(self, url: str) -> str | None:
        """Why an address is not of this site, or None."""
        parts = urllib.parse.urlsplit(url)
        path = urllib.parse.unquote(parts.path)
        if f"{parts.scheme}://{parts.netloc}" != self.origin:
            return "another address"
        if ".." in path.replace("\\", "/").split("/") or not any(path.startswith(p) for p in self.follow):
            return "not in follow"
        if any(path.startswith(p) for p in self.skip):
            return "in skip"
        return "it has a query" if parts.query and not self.queries else None

    def document_sha256(self) -> str | None:
        """The written agreement's, or None when the basis is not one. Without its document, an agreement is none."""
        if self.basis["kind"] != "agreement":
            return None
        try:
            raw = Path(self.basis["document"]).read_bytes()
        except OSError:
            raw = b""
        if not raw:
            raise SetupError(f"{self.name}: basis.document: the written agreement is not there, nothing is asked")
        return hashlib.sha256(raw).hexdigest()

    def said(self) -> dict:
        """The basis as the log and the preview show it."""
        return {k: v.isoformat() if isinstance(v, dt.date) else v for k, v in self.basis.items()}


def clean(url: str) -> str | None:
    """One writing for one page, or None when it is not a web address."""
    try:
        parts = urllib.parse.urlsplit(url.strip())
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return None
    if parts.scheme not in ("https", "http") or not host or parts.username is not None:
        return None
    host = f"[{host}]" if ":" in host else host
    netloc = host if port in (None, {"https": 443, "http": 80}[parts.scheme]) else f"{host}:{port}"
    path = urllib.parse.quote(parts.path or "/", safe="/%:@!$&'()*+,;=~")
    query = urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=~?")
    return urllib.parse.urlunsplit((parts.scheme, netloc, path, query, ""))


def _texts(raw: dict, key: str, wrong: list[str], need: bool = False) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value) or (need and not value):
        wrong.append(f"{key}: a list of texts" + (", one at least" if need else ""))
        return ()
    return tuple(dict.fromkeys(value))


def _paths(raw: dict, key: str, wrong: list[str], need: bool = False) -> tuple[str, ...]:
    paths = _texts(raw, key, wrong, need)
    wrong += [f"{key}: {p!r} is not a path such as /guide/" for p in paths
              if not p.startswith("/") or ".." in p.split("/") or "*" in p or "?" in p]
    return tuple(urllib.parse.unquote(p) for p in paths)


def _start(raw: dict, wrong: list[str]) -> tuple[tuple[str, ...], str]:
    urls, origins = [], set()
    for given in _texts(raw, "start", wrong, need=True):
        url = clean(given)
        parts = urllib.parse.urlsplit(url or "")
        if url is None or not (parts.scheme == "https" or parts.hostname in LOOPBACK):
            wrong.append(f"start: {given!r} is not an https address")
            continue
        urls.append(url)
        origins.add(f"{parts.scheme}://{parts.netloc}")
    if len(origins) > 1:
        wrong.append("start: one address a file; another site has its own file and its own basis")
    return tuple(urls), min(origins, default="")


def _basis(raw: object, usage: object, wrong: list[str]) -> dict:
    if not isinstance(raw, dict) or raw.get("kind") not in NEEDS:
        wrong.append(f"basis.kind: by what right the site is read, {', '.join(NEEDS)}")
        return {}
    kind = raw["kind"]
    known = {*NEEDS[kind], *MAY, *(("mining",) if kind == "agreement" else ())}
    wrong += [f"basis.{k}: not known for {kind}" for k in raw if k not in known]
    for key in dict.fromkeys((*NEEDS[kind], *(k for k in raw if k in known))):
        value = raw.get(key)
        if key in DATES:
            if type(value) is not dt.date:
                wrong.append(f"basis.{key}: a date, such as 2026-12-01")
        elif key == "mining":
            if not isinstance(value, bool):
                wrong.append("basis.mining: true or false")
        elif not isinstance(value, str) or not value.strip():
            wrong.append(f"basis.{key}: needed for {kind}")
    if kind == "open-licence" and not str(raw.get("proof")).startswith("https://"):
        wrong.append("basis.proof: the https address of the page that states the licence")
    if kind == "agreement" and isinstance(raw.get("document"), str) and not Path(raw["document"]).is_absolute():
        wrong.append("basis.document: the full path of the written agreement")
    if usage == "open" and kind == "agreement":
        wrong.append("usage: an agreement is given to one person or company, its pages are personal")
    if usage == "open" and "NC" in re.split(r"[^A-Z]+", str(raw.get("licence", "")).upper()):
        wrong.append("usage: a licence without commercial use is personal, open includes companies")
    return raw


def _limit(raw: dict, key: str, agreed: bool, wrong: list[str]) -> int:
    least, most, usual = LIMITS[key]
    value = raw.get(key, None if agreed and key.startswith("max_") else usual)
    if type(value) is not int or not least <= value <= most:
        wrong.append(f"{key}: a whole number from {least} to {most}" + (", as agreed" if value is None else ""))
        return least
    return value


def _selectors(raw: object, key: str, wrong: list[str]) -> dict[str, Selector]:
    out = {}
    if not isinstance(raw, dict):
        wrong.append(f"{key}: a table of names and selectors")
        return out
    for name, one in raw.items():
        try:
            out[name] = selector(one if isinstance(one, str) else "")
        except ValueError as e:
            wrong.append(f"{key}.{name}: {e}")
    return out


def parse(text: str) -> Site:
    """The site, or a SetupError that says everything wrong with its file at once."""
    try:
        raw = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as e:
        raise SetupError(f"the site's file is not TOML: {e}") from None
    if type(raw.get("site")) is not int or raw["site"] != VERSION:
        raise SetupError(f"site: this version reads the format {VERSION} (site = {VERSION})")
    wrong = [f"{k}: not known to this version" for k in raw if k not in KEYS]
    name, usage, queries, contact = raw.get("name"), raw.get("usage"), raw.get("queries", False), raw.get("contact", "")
    if not isinstance(name, str) or not NAME.match(name) or len(name) > 64:
        wrong.append("name: small letters, figures and dashes, 64 at most")
    if not isinstance(usage, str) or usage not in USAGES:
        wrong.append(f"usage: {' or '.join(USAGES)}")
    if not isinstance(queries, bool):
        wrong.append("queries: true or false")
    if not isinstance(contact, str) or not re.fullmatch(r"[\x20-\x7e]{0,200}", contact) or set(contact) & set("()"):
        wrong.append("contact: an address the site may write to, without accents or brackets")
    start, origin = _start(raw, wrong)
    follow, skip = _paths(raw, "follow", wrong, need=True), _paths(raw, "skip", wrong)
    keep = _texts(raw, "keep", wrong, need=True)
    wrong += [f"keep: {k!r} is not one of {', '.join(TYPES)}" for k in keep if k not in TYPES]
    basis = _basis(raw.get("basis"), usage, wrong)
    limits = {k: _limit(raw, k, basis.get("kind") == "agreement", wrong) for k in LIMITS}
    fields = _selectors(raw.get("fields", {}), "fields", wrong)
    columns = _selectors(raw.get("rows", {}), "rows", wrong)
    each = columns.pop("each", None)
    if "rows" in raw and (each is None or not columns):
        wrong.append("rows: each, the selector of one line, and one column at least")
    if wrong:
        raise SetupError("the site's file has to be corrected:\n" + "\n".join(f"- {w}" for w in wrong))
    return Site(name, origin, start, follow, keep, usage, basis, skip=skip, queries=queries, contact=contact,
                fields=fields, each=each, columns=columns, **limits)


def folder(root: Path) -> Path:
    return root / OWNER / "sites"


def names(root: Path) -> list[str]:
    return sorted(p.stem for p in folder(root).glob("*.toml"))


def load(root: Path, name: str) -> Site:
    """A site of the list. An address, or a name that has no file, is refused."""
    path = folder(root) / f"{name}.toml"
    if not NAME.match(name) or not path.is_file():
        raise SetupError(f"{name!r} is not on the list of sites that may be read, the files of {folder(root)}")
    try:
        if path.stat().st_size > MAX_BYTES:
            raise SetupError("the site's file is too large")
        site = parse(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as e:
        raise SetupError(f"the site's file cannot be read ({type(e).__name__})") from None
    if site.name != name:
        raise SetupError(f"name: the file is called {name}, it says {site.name}")
    return site
