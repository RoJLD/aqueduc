"""What a .torrent file says before anything is fetched: its one file, its size and its infohashes."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

MAX_BYTES = 16 * 1024 * 1024
DEPTH = 32


class TorrentError(ValueError):
    """A .torrent file that is not followed, and why."""


@dataclass(frozen=True)
class Torrent:
    name: str
    size: int
    hashes: tuple[str, ...]  # version 1, then version 2, those it has


def _read(raw: bytes, i: int, spans: dict[bytes, tuple[int, int]] | None = None, depth: int = 0) -> tuple[object, int]:
    """One bencoded value from ``i``, and where it ends. ``spans``: the places of the outer dictionary's values."""
    if depth > DEPTH:
        raise ValueError("too deep")
    head = raw[i:i + 1]
    if head == b"i":
        end = raw.index(b"e", i)
        return int(raw[i + 1:end]), end + 1
    if head == b"l":
        out, i = [], i + 1
        while raw[i:i + 1] != b"e":
            item, i = _read(raw, i, None, depth + 1)
            out.append(item)
        return out, i + 1
    if head == b"d":
        pairs, i = {}, i + 1
        while raw[i:i + 1] != b"e":
            key, start = _read(raw, i, None, depth + 1)
            if not isinstance(key, bytes):
                raise ValueError("key")
            pairs[key], i = _read(raw, start, None, depth + 1)
            if spans is not None:
                spans[key] = (start, i)
        return pairs, i + 1
    colon = raw.index(b":", i, i + 12)
    end = colon + 1 + int(raw[i:colon])
    if end > len(raw) or end <= colon:
        raise ValueError("length")
    return raw[colon + 1:end], end


def parse(raw: bytes) -> Torrent:
    if len(raw) > MAX_BYTES:
        raise TorrentError(".torrent file too large")
    spans: dict[bytes, tuple[int, int]] = {}
    try:
        body, _ = _read(raw, 0, spans)
        info = body[b"info"]  # type: ignore[index]
        name = info[b"name"].decode("utf-8")
        version_1, version_2 = b"pieces" in info, info.get(b"meta version") == 2
        if b"length" in info:
            size = info[b"length"]
        elif b"files" not in info and version_2 and list(info[b"file tree"]) == [info[b"name"]]:
            size = info[b"file tree"][info[b"name"]][b""][b"length"]
        else:
            raise TorrentError("more than one file: not followed yet")
        coded = raw[slice(*spans[b"info"])]
    except TorrentError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        raise TorrentError("not a .torrent file") from None
    if not name or name in (".", "..") or any(c in name for c in "/\\\0") or not isinstance(size, int) or size <= 0:
        raise TorrentError("not a usable file name or size")
    hashes = []
    if version_1:
        hashes.append(hashlib.sha1(coded, usedforsecurity=False).hexdigest())
    if version_2:
        hashes.append(hashlib.sha256(coded).hexdigest())
    if not hashes:
        raise TorrentError("not a .torrent file")
    return Torrent(name, size, tuple(hashes))
