"""A fiche: one TOML file that says what to collect, for whose use and where, so that no setting lives in the code.

    fiche = 1
    name = "my-rates"
    usage = "company"                # "personal": for its owner's personal use alone
    prices = ["ecb:EUR/USD"]
    lists = ["dechets/sites"]
    accounts = ["sec:0000000000"]    # listed companies, by their SEC number
    vehicles = ["car:ford/mondeo/2007"]
    photos = ["Ford Mondeo Mk III"]  # categories of Wikimedia Commons
    apps = false                     # true: also what the apps of the folder ask for
    keep_raw_days = 30               # without it, every raw copy is kept
    folder = "/full/path"            # without it, the one HUB_DATA names

It never holds a key. A name this version does not know is refused: a setting that does nothing would mislead.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from . import accounts, feed, lists, photos, vehicles
from . import run as prices
from .raw import prune
from .sources import ALL, sec, stooq

VERSION = 1
HELD = ("prices", "accounts", "vehicles", "photos")
MAX_BYTES = 256 * 1024
NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
FOR = {"personal": feed.USAGES, "company": ("open",)}  # whose use, and the rights of use it may read
KEYS = ("fiche", "name", "usage", "prices", "lists", "accounts", "vehicles", "photos", "apps", "folder",
        "keep_raw_days")


@dataclass(frozen=True)
class Fiche:
    name: str
    usage: str
    prices: tuple[str, ...] = ()
    lists: tuple[str, ...] = ()
    apps: bool = False
    accounts: tuple[str, ...] = ()
    folder: str | None = None
    vehicles: tuple[str, ...] = ()
    keep_raw_days: int | None = None
    photos: tuple[str, ...] = ()

    @property
    def rights(self) -> tuple[str, ...]:
        return FOR[self.usage]

    @property
    def asks_prices(self) -> bool:
        return bool(self.prices) or self.apps


def _strings(raw: dict, key: str, wrong: list[str]) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        wrong.append(f"{key}: a list of texts")
        return ()
    return tuple(dict.fromkeys(value))


def _wrong_price(ref: str, usage: str) -> str | None:
    source = next((s for s in ALL if s.NAME == ref.split(":")[0]), None)
    if not feed.REF.match(ref) or source is None:
        return f"prices: {ref!r} is not a reference of {', '.join(s.NAME for s in ALL)}, such as ecb:EUR/USD"
    if source.USAGE not in FOR.get(usage, feed.USAGES):
        return f"prices: {ref} is for its reader's personal use alone, a company may not collect it (docs/sources.md)"
    return None


def parse(text: str) -> Fiche:
    """The fiche, or a SetupError that says everything wrong with it at once."""
    try:
        raw = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as e:
        raise feed.SetupError(f"the fiche is not TOML: {e}") from None
    if type(raw.get("fiche")) is not int or raw["fiche"] != VERSION:
        raise feed.SetupError(f"fiche: this version reads the format {VERSION} (fiche = {VERSION})")
    wrong = [f"{k}: not known to this version" for k in raw if k not in KEYS]
    name, usage, apps, folder = raw.get("name"), raw.get("usage"), raw.get("apps", False), raw.get("folder")
    if not isinstance(name, str) or not NAME.match(name):
        wrong.append("name: small letters, figures and dashes, 64 at most")
    if not isinstance(usage, str) or usage not in FOR:
        wrong.append(f"usage: {' or '.join(FOR)}")
        usage = ""
    if not isinstance(apps, bool):
        wrong.append("apps: true or false")
    if folder is not None and not isinstance(folder, str):
        wrong.append("folder: a full path")
    days = raw.get("keep_raw_days")
    if days is not None and (type(days) is not int or not 1 <= days <= 3650):
        wrong.append("keep_raw_days: a number of days, from 1 to 3650")
    refs, topics = _strings(raw, "prices", wrong), _strings(raw, "lists", wrong)
    wrong += [why for ref in refs if (why := _wrong_price(ref, usage))]
    companies = _strings(raw, "accounts", wrong)
    wrong += [why for ref in companies if (why := accounts.wrong(ref))]
    models = _strings(raw, "vehicles", wrong)
    wrong += [why for ref in models if (why := vehicles.wrong(ref))]
    categories = _strings(raw, "photos", wrong)
    wrong += [why for c in categories if (why := photos.wrong(c))]
    wrong += [f"lists: no list on {t!r}, there are {', '.join(lists.TOPICS)}" for t in topics if t not in lists.TOPICS]
    if len(refs) > prices.MAX_REFS:
        wrong.append(f"prices: more than {prices.MAX_REFS}")
    if len(companies) > accounts.MAX_REFS:
        wrong.append(f"accounts: more than {accounts.MAX_REFS}")
    if len(models) > vehicles.MAX_REFS:
        wrong.append(f"vehicles: more than {vehicles.MAX_REFS}")
    if len(categories) > photos.MAX_CATEGORIES:
        wrong.append(f"photos: more than {photos.MAX_CATEGORIES}")
    if not wrong and not (refs or topics or companies or models or categories or apps):
        wrong.append("nothing to collect: fill in prices, lists, accounts, vehicles, photos or apps")
    if wrong:
        raise feed.SetupError("the fiche has to be corrected:\n" + "\n".join(f"- {w}" for w in wrong))
    return Fiche(name, usage, refs, topics, apps, companies, folder, models, days, categories)


def load(path: Path) -> Fiche:
    try:
        if path.stat().st_size > MAX_BYTES:
            raise feed.SetupError("the fiche is too large")
        return parse(path.read_text(encoding="utf-8-sig"))  # Notepad may put a mark first
    except OSError as e:
        raise feed.SetupError(f"the fiche cannot be read ({type(e).__name__})") from None
    except UnicodeDecodeError:
        raise feed.SetupError("the fiche is not in UTF-8") from None


def root_of(fiche: Fiche, env: Mapping[str, str]) -> Path:
    if fiche.folder is None:
        return feed.common_root(env.get(feed.ENV))
    return feed.common_root(fiche.folder, "folder")


def _holder(root: Path) -> Path:
    return root / feed.OWNER / "fiche.json"


def _held(root: Path) -> dict[str, str]:
    """What this folder's feeds hold (prices, accounts, vehicles, photos), and the fiche each comes from.

    A feed is written whole: two fiches would erase each other's.
    """
    path = _holder(root)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        held = {what: raw[what] for what in HELD if what in raw}
        if held and all(NAME.match(name) for name in held.values()):
            return held
    except (OSError, ValueError, TypeError):
        pass
    raise feed.SetupError(f"{path} cannot be read: it names the fiche that collects this folder's prices")


def held_by(root: Path, what: str = "prices") -> str | None:
    return _held(root).get(what)


def _companies(fiche: Fiche, root: Path) -> list[str]:
    return sorted(set(fiche.accounts) | (set(feed.read_wants(root, accounts.TOPIC)[0]) if fiche.apps else set()))


def _models(fiche: Fiche, root: Path) -> list[str]:
    return sorted(set(fiche.vehicles) | (set(feed.read_wants(root, vehicles.TOPIC)[0]) if fiche.apps else set()))


def _asks(fiche: Fiche, root: Path) -> list[str]:
    """Which of the feeds that are written whole this fiche fills."""
    asks = (fiche.asks_prices, _companies(fiche, root), _models(fiche, root), fiche.photos)
    return [what for what, asked in zip(HELD, asks, strict=True) if asked]


def _check_folder(fiche: Fiche, root: Path) -> None:
    for what in _asks(fiche, root):
        holder = held_by(root, what)
        if holder not in (None, fiche.name):
            raise feed.SetupError(f"the {what} of this folder come from the fiche {holder}: add yours to it, choose "
                                  f"another folder, or delete {_holder(root)} to replace it")
    if fiche.asks_prices and "personal" not in fiche.rights and feed.previous(root, "personal", prices.TOPIC):
        raise feed.SetupError("this folder holds prices for personal use: give the company a folder of its own")


def _wanted(fiche: Fiche, root: Path) -> list[str]:
    """What a run would ask for: the fiche's references, then those of the folder's apps when it says so."""
    refs = set(fiche.prices) | (set(feed.read_wants(root, prices.TOPIC)[0]) if fiche.apps else set())
    return sorted(refs)


def preview(fiche: Fiche, root: Path, env: Mapping[str, str]) -> dict:
    """What a run would ask for and write. Nothing is asked, nothing is written."""
    _check_folder(fiche, root)
    out: dict = {"fiche": fiche.name, "usage": fiche.usage, "folder": str(root), "prices": {}, "lists": {},
                 "accounts": [], "vehicles": [], "photos": list(fiche.photos), "writes": [], "notes": []}
    topics = list(fiche.lists)
    if fiche.asks_prices:
        refs = _wanted(fiche, root)
        for s in ALL:
            mine = [r for r in refs if r.split(":")[0] == s.NAME]
            if mine and s.USAGE not in fiche.rights:
                out["notes"].append(f"not asked, for personal use alone: {', '.join(mine)}")
            elif mine or s.NAME == "ecb":
                out["prices"][s.NAME] = {"usage": s.USAGE, "refs": mine}
        out["notes"].append("the ECB's rates come with any prices")
        if stooq.NAME in out["prices"] and not env.get(stooq.KEY):
            out["notes"].append(f"{stooq.KEY} is not set: Stooq will give nothing")
        topics.insert(0, prices.TOPIC)
    if companies := _companies(fiche, root):
        out["accounts"] = companies
        topics.append(accounts.TOPIC)
        if not env.get(sec.KEY):
            out["notes"].append(f"{sec.KEY} is not set: the SEC will not be asked")
    if models := _models(fiche, root):
        out["vehicles"] = models
        topics.append(vehicles.TOPIC)
    if fiche.photos:
        topics.append(photos.TOPIC)
    known = lists.known(root)
    for s in (s for s in lists.ALL if s.TOPIC in fiche.lists):
        last = known[s.NAME] if isinstance(known.get(s.NAME), dict) else {}
        out["lists"][s.NAME] = {"topic": s.TOPIC, "source": s.SOURCE, "usage": s.USAGE,
                                "rows_held": last.get("rows", 0), "last_checked": last.get("checked")}
    out["writes"] = [str(feed.feed_path(root, u, t)) for t in topics for u in feed.USAGES]
    out["writes"].append(str(root / feed.OWNER / "raw"))
    if fiche.keep_raw_days:
        out["notes"].append(f"deletes every raw copy of this folder older than {fiche.keep_raw_days} days")
    return out


def run(fiche: Fiche, root: Path, live: Callable[[dt.datetime], object], now: dt.datetime,
        env: Mapping[str, str]) -> tuple[dict, bool]:
    """The fiche's collections, and whether each gave something. ``live``: opens the raw copies of a run."""
    _check_folder(fiche, root)
    said: dict = {"fiche": fiche.name}
    good = True
    if asks := _asks(fiche, root):
        feed.write_json(_holder(root), {"v": 1, **_held(root), **dict.fromkeys(asks, fiche.name)})
    if "prices" in asks:
        got = prices.run(root, live(now), now, env, extra=fiche.prices, apps=fiche.apps, rights=fiche.rights)
        said["prices"] = got
        good = any(f["collected"] for f in got["feeds"].values())
        now += dt.timedelta(seconds=1)  # the raw copies of each collection have their own folder
    if "accounts" in asks:
        said["accounts"] = accounts.run(root, live(now), now, env, extra=fiche.accounts, apps=fiche.apps)
        good = good and not accounts.failed(said["accounts"])
        now += dt.timedelta(seconds=1)
    if "vehicles" in asks:
        said["vehicles"] = vehicles.run(root, live(now), now, extra=fiche.vehicles, apps=fiche.apps)
        good = good and not vehicles.failed(said["vehicles"])
        now += dt.timedelta(seconds=1)
    if "photos" in asks:
        said["photos"] = photos.run(root, live(now), now, fiche.photos)
        good = good and not photos.failed(said["photos"])
        now += dt.timedelta(seconds=1)
    if fiche.lists:
        said["lists"] = lists.run(root, live(now), now, fiche.lists)
        good = good and not any("fault" in x for x in said["lists"]["lists"].values())
    if fiche.keep_raw_days:
        said["raw"] = prune(root, fiche.keep_raw_days, now)
        good = good and "fault" not in said["raw"]
    return said, good
