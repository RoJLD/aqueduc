"""The engine that fetches files, a program apart: add, state, pause, resume, remove. qBittorrent 5.2 or later.

Its key gives every right over it, so it is sent to a private address or over https alone, and never put in an error.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable

from .feed import SetupError

TIMEOUT = 20
MAX_BYTES = 8 * 1024 * 1024
OVERLAY = ipaddress.ip_network("100.64.0.0/10")  # the addresses of a private network such as Tailscale's


class EngineError(RuntimeError):
    """The engine refused, or answered something else than expected."""


class EngineDown(EngineError):
    """The engine does not answer."""


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def send(req: urllib.request.Request) -> bytes:
    """Straight to the engine: no proxy, no redirection, either would be given the key."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)
    with opener.open(req, timeout=TIMEOUT) as r:
        return r.read(MAX_BYTES)


def _address(raw: str) -> str:
    parts = urllib.parse.urlsplit(raw.strip())
    host = parts.hostname or ""
    try:
        ip = ipaddress.ip_address(host)
        near = ip.is_private or ip in OVERLAY
    except ValueError:
        near = host == "localhost"
    if not host or parts.username or not (parts.scheme == "https" or (parts.scheme == "http" and near)):
        raise SetupError("the engine's address must be https, or http on a private address")
    return raw.strip().rstrip("/")


class QBittorrent:
    def __init__(self, address: str, key: str, category: str = "aqueduc",
                 send: Callable[[urllib.request.Request], bytes] = send) -> None:
        if not key.strip():
            raise SetupError("the engine's key is not set")
        self._base, self._key, self._category, self._send = _address(address), key.strip(), category, send

    def _call(self, path: str, body: bytes | None = None, kind: str = "application/x-www-form-urlencoded") -> bytes:
        head = {"Authorization": f"Bearer {self._key}", "Content-Type": kind}
        req = urllib.request.Request(f"{self._base}/api/v2/{path}", body, head)  # noqa: S310  checked in _address
        try:
            return self._send(req)
        except urllib.error.HTTPError as e:
            raise EngineError(f"HTTP {e.code}") from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            raise EngineDown(type(getattr(e, "reason", e)).__name__) from None

    def _list(self, **query: str) -> list[dict]:
        try:
            got = json.loads(self._call("torrents/info?" + urllib.parse.urlencode(query)))
            return [t for t in got if isinstance(t, dict)]
        except (ValueError, TypeError):
            raise EngineError("an answer that is not a list") from None

    def _order(self, path: str, **form: str) -> None:
        self._call(f"torrents/{path}", urllib.parse.urlencode(form).encode())

    def add(self, torrent: bytes, ratio: float) -> str:
        """The engine's own id: a hybrid torrent's is not its version 1 infohash."""
        mark = uuid.uuid4().hex
        parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                 for k, v in (("category", self._category), ("ratioLimit", ratio))]
        parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="torrents"; filename="a.torrent"\r\n'
                     "Content-Type: application/x-bittorrent\r\n\r\n".encode() + torrent + b"\r\n")
        said = self._call("torrents/add", b"".join(parts) + f"--{mark}--\r\n".encode(),
                          f"multipart/form-data; boundary={mark}")
        try:
            return str(json.loads(said)["added_torrent_ids"][0])
        except (ValueError, KeyError, TypeError, IndexError):
            raise EngineError("no id for what was added: qBittorrent 5.2 or later is needed") from None

    def find(self, hashes: tuple[str, ...] | list[str]) -> str | None:
        """What was added in a former run, in Aqueduc's category alone: the rest is the person's."""
        for t in self._list(category=self._category):
            if set(hashes) & {t.get("hash"), t.get("infohash_v1"), t.get("infohash_v2")}:
                return t.get("hash")
        return None

    def state(self, id: str) -> dict | None:
        got = self._list(hashes=id)
        return got[0] if got else None

    def pause(self, id: str) -> None:
        self._order("stop", hashes=id)

    def resume(self, id: str) -> None:
        self._order("start", hashes=id)

    def remove(self, id: str, data: bool = False) -> None:
        self._order("delete", hashes=id, deleteFiles=str(data).lower())
