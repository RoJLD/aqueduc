"""The raw copies: every answer of a source as it came, so that a run can be read again without the network.

``<HUB_DATA>/etl/raw/<run>/``: one file per answer and ``index.json`` (request, time, SHA-256). A request is named
without its key: the key is added at the last moment and never kept, printed or put in an error. An answer that names
persons is cleaned before it is written (``cleaned`` in the index).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

from . import __version__
from .feed import OWNER, instant, stamp, write_json

MAX_BYTES = 64 * 1024 * 1024
Clean = Callable[[bytes], bytes]
TIMEOUT = 120  # Euronext prepares its file when asked


class FetchError(RuntimeError):
    """A source that did not answer as it should; its words never hold a key. ``stop``: ask it nothing more now."""

    def __init__(self, why: str, stop: bool = False) -> None:
        super().__init__(why)
        self.stop = stop


def http_get(url: str) -> bytes:
    """One GET, https alone. The error says the host and the status, never the address: it may hold a key."""
    host = urllib.parse.urlsplit(url).hostname
    if not url.startswith("https://"):
        raise FetchError(f"{host}: not https")
    agent = {"User-Agent": f"aqueduc/{__version__}"}
    req = urllib.request.Request(url, headers=agent)  # noqa: S310  https, checked above
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310
            body = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise FetchError(f"{host}: HTTP {e.code}", stop=e.code in (401, 403, 418, 429)) from None
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        raise FetchError(f"{host}: {type(getattr(e, 'reason', e)).__name__}") from None
    if len(body) > MAX_BYTES:
        raise FetchError(f"{host}: more than {MAX_BYTES} bytes")
    return body


class Direct:
    """Asks the sources and writes nothing."""

    needs_key = True

    def __init__(self, get: Callable[[str], bytes] = http_get,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._get, self._clock, self._sleep = get, clock, sleep
        self._asked: set[str] = set()

    def now(self) -> dt.datetime:
        return self._clock().replace(microsecond=0)

    def get(self, url: str, secret: dict[str, str] | None = None, pause: float = 0.0,
            clean: Clean | None = None) -> tuple[bytes, dt.datetime]:
        """The answer, and when it was known here. ``secret``: parameters sent and never kept.

        ``clean`` takes out of an answer what must not be kept, such as the names of persons: only what it gives back
        leaves this function, or is written.
        """
        host = urllib.parse.urlsplit(url).hostname or ""
        if pause and host in self._asked:
            self._sleep(pause)
        self._asked.add(host)
        body = self._get(url + ("&" + urllib.parse.urlencode(secret) if secret else ""))
        if any(v and v.encode() in body for v in (secret or {}).values()):
            raise FetchError(f"{host}: the answer repeats the key, it is not kept", stop=True)
        return clean(body) if clean else body, self.now()


class Live(Direct):
    """Asks the sources and keeps what they answer."""

    def __init__(self, root: Path, now: dt.datetime, get: Callable[[str], bytes] = http_get,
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
            clean: Clean | None = None) -> tuple[bytes, dt.datetime]:
        body, at = super().get(url, secret, pause, clean)
        self._dir.mkdir(parents=True, exist_ok=True)
        name = f"{len(self._index):04d}.bin"
        path = self._dir / name
        path.touch(mode=0o600)
        path.write_bytes(body)
        self._index.append({"file": name, "url": url, "at": stamp(at), "sha256": hashlib.sha256(body).hexdigest(),
                            **({"cleaned": True} if clean else {})})
        write_json(self._dir / "index.json", {"v": 1, "refs": self._refs, "answers": self._index})
        return body, at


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
            clean: Clean | None = None) -> tuple[bytes, dt.datetime]:
        """The copy is already as ``clean`` left it."""
        if url not in self._answers:
            raise FetchError("not in the raw copies of this run")
        path, answer = self._answers[url]
        body = path.read_bytes()
        if hashlib.sha256(body).hexdigest() != answer["sha256"]:
            raise FetchError(f"{answer['file']} is not the answer that was kept")
        return body, instant(answer["at"])

    def refs(self, wanted: list[str]) -> list[str]:
        return self._refs
