"""The raw copies: every answer of a source as it came, so that a run can be read again without the network.

``<HUB_DATA>/etl/raw/<run>/``: one file per answer and ``index.json`` (request, time, SHA-256). A request is named
without its key: the key is added at the last moment and never kept, printed or put in an error. An answer that names
persons is cleaned before it is written (``cleaned`` in the index).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import http.client
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections.abc import Callable
from pathlib import Path

from . import __version__
from .feed import OWNER, instant, stamp, write_json

MAX_BYTES = 64 * 1024 * 1024
Clean = Callable[[bytes], bytes]
Sift = Callable[[io.BufferedIOBase], bytes]  # reads a very large answer as it comes, and gives what is kept of it
RUN = re.compile(r"\d{8}T\d{6}Z")
COPY = re.compile(r"\d{4,}\.bin")
TRIES, PAUSE = 3, 5  # for a large answer that stops on the way: times without a byte, seconds between
TIMEOUT = 120  # Euronext prepares its file when asked


class FetchError(RuntimeError):
    """A source that did not answer as it should; its words never hold a key. ``stop``: ask it nothing more now."""

    def __init__(self, why: str, stop: bool = False) -> None:
        super().__init__(why)
        self.stop = stop


class _Stay(urllib.request.HTTPRedirectHandler):
    """A redirection is an error: who is behind a contact is told to the host that asked for it, and to no other."""

    def redirect_request(self, *_) -> None:
        return None


class _Long(io.RawIOBase):
    """A very large answer, read as it comes. When the connection drops, the rest is asked for from where it stopped,
    as long as the file is still the same and each part brings something."""

    def __init__(self, answer, again: Callable[[dict[str, str]], http.client.HTTPResponse]) -> None:
        self._answer, self._again, self._at = answer, again, 0
        self._whole = int(answer.headers.get("Content-Length") or 0)
        self._mark = answer.headers.get("ETag") or answer.headers.get("Last-Modified") or ""
        self._tries = TRIES

    def readable(self) -> bool:
        return True

    def readinto(self, room) -> int:
        while True:
            try:
                got = self._answer.read(len(room))
                if got or self._at >= self._whole:  # at the end, or of an unknown length
                    break
                why: Exception = OSError("cut short")
            except (http.client.HTTPException, OSError) as e:
                why = e
            self._resume(why)
        room[:len(got)] = got
        self._at += len(got)
        if got:
            self._tries = TRIES
        return len(got)

    def _resume(self, why: Exception) -> None:
        if not self._mark or not self._whole or not self._tries:
            raise why
        self._tries -= 1
        self._answer.close()
        time.sleep(PAUSE)
        self._answer = self._again({"Range": f"bytes={self._at}-", "If-Range": self._mark})
        if self._answer.status != http.client.PARTIAL_CONTENT:
            raise OSError("changed while it was read")

    def close(self) -> None:
        self._answer.close()
        super().close()


def http_get(url: str, contact: str = "", sift: Sift | None = None) -> bytes:
    """One GET, https alone. ``contact``: added to the program's name for a host that asks for one.
    ``sift``: reads the answer in place of keeping it whole; what it gives back is held to ``MAX_BYTES``.

    The error says the host and the status, never the address: it may hold a key.
    """
    host = urllib.parse.urlsplit(url).hostname
    if not url.startswith("https://"):
        raise FetchError(f"{host}: not https")
    agent = {"User-Agent": f"aqueduc/{__version__} {contact}".strip()}
    ask = urllib.request.build_opener(_Stay).open if contact else urllib.request.urlopen

    def send(more: dict[str, str]) -> http.client.HTTPResponse:
        return ask(urllib.request.Request(url, headers={**agent, **more}), timeout=TIMEOUT)  # noqa: S310  https, above
    try:
        with send({}) as r:
            body = sift(io.BufferedReader(_Long(r, send), 1 << 16)) if sift else r.read(MAX_BYTES + 1)
            # Some answer so without being asked.
            if not sift and len(body) <= MAX_BYTES and r.headers.get("Content-Encoding") == "gzip":
                body = zlib.decompressobj(zlib.MAX_WBITS | 16).decompress(body, MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise FetchError(f"{host}: HTTP {e.code}", stop=e.code in (401, 403, 418, 429)) from None
    except (urllib.error.URLError, http.client.HTTPException, OSError, zlib.error) as e:
        raise FetchError(f"{host}: {type(getattr(e, 'reason', e)).__name__}") from None
    if len(body) > MAX_BYTES:
        raise FetchError(f"{host}: more than {MAX_BYTES} bytes")
    return body


def site(host: str) -> str:
    """Who answers behind a host: Wikipedia's languages are one, to be asked slowly and left at the first refusal."""
    return "wikipedia.org" if host.endswith(".wikipedia.org") else host


class Direct:
    """Asks the sources and writes nothing."""

    needs_key = True

    def __init__(self, get: Callable[..., bytes] = http_get,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._get, self._clock, self._sleep = get, clock, sleep
        self._asked: set[str] = set()

    def now(self) -> dt.datetime:
        return self._clock().replace(microsecond=0)

    def get(self, url: str, secret: dict[str, str] | None = None, pause: float = 0.0,
            clean: Clean | None = None, contact: str = "", sift: Sift | None = None) -> tuple[bytes, dt.datetime]:
        """The answer, and when it was known here. ``secret``: parameters sent and never kept.

        ``contact``: who runs the program, for a host that asks; sent and never kept either.

        ``clean`` takes out of an answer what must not be kept, such as the names of persons: only what it gives back
        leaves this function, or is written. ``sift`` does the same of an answer too large to be held, while it comes.
        """
        host = urllib.parse.urlsplit(url).hostname or ""
        if pause and site(host) in self._asked:
            self._sleep(pause)
        self._asked.add(site(host))
        full = url + ("&" + urllib.parse.urlencode(secret) if secret else "")
        more = {**({"contact": contact} if contact else {}), **({"sift": sift} if sift else {})}
        body = self._get(full, **more)
        if any(v and v.encode() in body for v in (secret or {}).values()):
            raise FetchError(f"{host}: the answer repeats the key, it is not kept", stop=True)
        return clean(body) if clean else body, self.now()


class Live(Direct):
    """Asks the sources and keeps what they answer."""

    def __init__(self, root: Path, now: dt.datetime, get: Callable[..., bytes] = http_get,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(get, clock, sleep)
        self.run = now.strftime("%Y%m%dT%H%M%SZ")
        self._dir = root / OWNER / "raw" / self.run
        self._index: list[dict] = []
        self._refs: list[str] = []

    def refs(self, wanted: list[str]) -> list[str]:
        """The references of this run, kept with its answers so that a replay asks the same."""
        self._refs = wanted
        return wanted

    def get(self, url: str, secret: dict[str, str] | None = None, pause: float = 0.0,
            clean: Clean | None = None, contact: str = "", sift: Sift | None = None) -> tuple[bytes, dt.datetime]:
        body, at = super().get(url, secret, pause, clean, contact, sift)
        self._dir.mkdir(parents=True, exist_ok=True)
        name = f"{len(self._index):04d}.bin"
        path = self._dir / name
        path.touch(mode=0o600)
        path.write_bytes(body)
        self._index.append({"file": name, "url": url, "at": stamp(at), "sha256": hashlib.sha256(body).hexdigest(),
                            **({"cleaned": True} if clean or sift else {})})
        write_json(self._dir / "index.json", {"v": 1, "refs": self._refs, "answers": self._index})
        return body, at


def _delete(folder: Path) -> None:
    files = list(folder.iterdir())
    if any(f.name != "index.json" and not COPY.fullmatch(f.name) for f in files):
        raise OSError("a file that is not a raw copy")
    for f in sorted(files, key=lambda f: f.name == "index.json"):  # the index last: what is left can still be told
        f.unlink()
    folder.rmdir()


def prune(root: Path, days: int, now: dt.datetime) -> dict:
    """Deletes the runs older than ``days``. A folder that holds anything else, or is a link, is left alone."""
    raw, before = root / OWNER / "raw", now - dt.timedelta(days=days)
    deleted, left = 0, 0
    for folder in sorted(raw.iterdir()) if raw.is_dir() else ():
        if not RUN.fullmatch(folder.name) or folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            continue
        try:
            if dt.datetime.strptime(folder.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.UTC) < before:
                _delete(folder)
                deleted += 1
        except (OSError, ValueError):
            left += 1
    return {"deleted": deleted, **({"fault": f"{left} old runs could not be deleted"} if left else {})}


class Replay:
    """Answers from the raw copies of one run, with their own times: no network."""

    needs_key = False

    def __init__(self, root: Path, run: str) -> None:
        self.run = run
        folder = root / OWNER / "raw" / run
        if Path(run).name != run or not (folder / "index.json").is_file():
            raise FetchError(f"no raw copy of the run {run}")
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        if index.get("v") != 1:
            raise FetchError(f"the raw copies of {run} are of another format")
        self._refs = index["refs"]
        self._answers = {a["url"]: (folder / Path(a["file"]).name, a) for a in index["answers"]}

    def get(self, url: str, secret: dict[str, str] | None = None, pause: float = 0.0,
            clean: Clean | None = None, contact: str = "", sift: Sift | None = None) -> tuple[bytes, dt.datetime]:
        """The copy is already as ``clean`` or ``sift`` left it."""
        if url not in self._answers:
            raise FetchError("not in the raw copies of this run")
        path, answer = self._answers[url]
        body = path.read_bytes()
        if hashlib.sha256(body).hexdigest() != answer["sha256"]:
            raise FetchError(f"{answer['file']} is not the answer that was kept")
        return body, instant(answer["at"])

    def refs(self, wanted: list[str]) -> list[str]:
        return self._refs
