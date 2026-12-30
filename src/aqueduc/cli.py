"""aqueduc check FICHE | preview FICHE | run [FICHE] | lists | accounts | vehicles | replay RUN | wants |
daily FICHE | schedule FICHE | ask FILE | fetch | files | site | maps:

one collection for the apps that delegate it."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from . import accounts, crawl, daily, feed, fiche, files, lists, maps, photos, site, torrent, vehicles
from .engine import QBittorrent
from .raw import FetchError, Live, Replay
from .run import TOPIC, collect, run
from .sources import sec


def _print(body: object) -> None:
    if sys.stdout is None:  # started by a task, without a window
        return
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(body, ensure_ascii=False, indent=2))


def _replay(root, name: str) -> dict:
    """What a former run gives when it is read again: printed, never written over the feeds in place."""
    web = Replay(root, name)
    now = dt.datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.UTC)
    companies = [r for r in web.refs([]) if sec.REF.match(r)]
    if companies:
        return accounts.replay(web, now, companies)
    if models := [r for r in web.refs([]) if vehicles.want(r)]:
        return vehicles.replay(web, now, models)
    if pictures := [r for r in web.refs([]) if r.startswith(photos.PREFIX)]:
        return photos.replay(web, now, pictures)
    names = [r for r in web.refs([]) if ":" not in r]  # a list is named whole, a price by its reference
    if names:
        return lists.replay(web, now, names)
    records, report = collect(root, web, now, {})
    return {**report, "records": records}


def _limit(env: Mapping[str, str]) -> int:
    """The room files may take, in bytes. It has no default: it is the person's choice."""
    try:
        gigabytes = float(env.get("AQUEDUC_FILES_MAX_GB", ""))
        if 0 < gigabytes < 1e6:
            return int(gigabytes * 1e9)
    except ValueError:
        pass
    raise feed.SetupError("AQUEDUC_FILES_MAX_GB is not set: the room the files may take, in gigabytes")


def _fetch(root: Path, now: dt.datetime, env: Mapping[str, str]) -> int:
    limit = _limit(env)
    engine = QBittorrent(env.get("AQUEDUC_QBT_URL", ""), env.get("AQUEDUC_QBT_KEY", ""))
    requests = files.fetch(root, Path(env.get("AQUEDUC_QBT_FOLDER", "")), engine, limit, now)
    _print(requests)
    return 1 if any("fault" in q for q in requests.values()) else 0


def _ask(root: Path, a: argparse.Namespace, now: dt.datetime) -> int:
    if not a.file.is_file() or a.file.stat().st_size > torrent.MAX_BYTES:
        raise feed.SetupError("the .torrent file does not exist, or is too large")
    _print({"asked": files.ask(root, a.file.read_bytes(), sha256=a.sha256, usage=a.usage, source=a.source,
                               licence=a.licence, now=now)})
    return 0


def _fiche(path: Path, cmd: str, now: dt.datetime) -> int:
    f = fiche.load(path)
    if cmd == "check":
        _print({"fiche": f.name, "usage": f.usage, "good": True})
        return 0
    root = fiche.root_of(f, os.environ)
    if cmd == "preview":
        _print(fiche.preview(f, root, os.environ))
        return 0
    said, good = fiche.run(f, root, lambda at: Live(root, at), now, os.environ)
    _print(said)
    return 0 if good else 1


def _daily(a: argparse.Namespace, now: dt.datetime) -> int:
    if a.cmd == "schedule":
        _print(daily.schedule(a.fiche, a.at, apply=a.apply, remove=a.remove))
        return 0
    f = fiche.load(a.fiche)
    root = fiche.root_of(f, os.environ)
    said = daily.run(f, root, lambda at: Live(root, at), now, os.environ)
    _print(said)
    return 0 if said["good"] else 1


def _sites(root: Path, now: dt.datetime) -> dict:
    """Every file of the list: by what right its site is read, until when, or what is wrong with it."""
    said: dict = {}
    for name in site.names(root):
        try:
            one = site.load(root, name)
            one.document_sha256()
            until = one.basis.get("until")
            said[name] = {"address": one.origin, "basis": one.basis["kind"], "usage": one.usage,
                          "until": until and until.isoformat(), "may_be_read": not one.over(now.date())}
        except feed.SetupError as e:
            said[name] = {"may_be_read": False, "fault": str(e)}
    return said


def _site(root: Path, a: argparse.Namespace, now: dt.datetime) -> int:
    if a.do == "list":
        _print(_sites(root, now))
        return 0
    if not a.name:
        raise feed.SetupError("the name of a site of the list is needed: aqueduc site list")
    one = site.load(root, a.name)
    if a.do == "preview":
        _print(crawl.preview(root, one, now))
        return 0
    said = crawl.run(root, one, now)
    _print(said)
    return 1 if "fault" in said else 0


def _maps(root: Path, names: list[str], now: dt.datetime) -> int:
    if not names:
        raise feed.SetupError("no map is asked for: etl/maps holds no .toml file")
    said = [maps.run(root, name, now) for name in names]
    _print(said)
    return 1 if any("fault" in x for x in said) else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aqueduc", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, what in (("check", "say what is wrong in a fiche; asks and writes nothing"),
                       ("preview", "what a fiche would collect and write; asks and writes nothing")):
        sub.add_parser(name, help=what).add_argument("fiche", type=Path)
    np = sub.add_parser("run", help="collect once and write the feeds (exit 1 when nothing could be collected)")
    np.add_argument("fiche", type=Path, nargs="?", help="what to collect; without it, the prices the apps want")
    dp = sub.add_parser("daily", help="collect a fiche, keep its report in etl/daily.json (exit 1 when a part fails)")
    dp.add_argument("fiche", type=Path)
    tp = sub.add_parser("schedule", help="the Windows task that collects a fiche each day: the plan, unless --apply")
    tp.add_argument("fiche", type=Path)
    tp.add_argument("--at", default=daily.AT, help=f"the hour of this computer (default {daily.AT})")
    do = tp.add_mutually_exclusive_group()
    do.add_argument("--apply", action="store_true", help="set the task, or change its hour")
    do.add_argument("--remove", action="store_true", help="take the task away; what was collected stays")
    lp = sub.add_parser("lists", help="check the whole lists, download what changed (exit 1 when one has a fault)")
    lp.add_argument("topics", nargs="*", metavar="TOPIC", help=f"all when none is named: {', '.join(lists.TOPICS)}")
    sub.add_parser("accounts", help="read the accounts of the companies the apps want (exit 1 when one has a fault)")
    sub.add_parser("vehicles", help="read the characteristics of the vehicles the apps want (exit 1 on a fault)")
    rp = sub.add_parser("replay", help="read a former run's raw copies again, without the network; writes nothing")
    rp.add_argument("run", help="the run, such as 20261226T060000Z")
    sub.add_parser("wants", help="what the apps ask for")
    ap = sub.add_parser("ask", help="ask for the one file of a .torrent file")
    ap.add_argument("file", type=Path)
    ap.add_argument("--sha256", required=True, help="the file's, as its publisher gives it")
    ap.add_argument("--usage", required=True, choices=feed.USAGES, help="who may use it: anyone, or its owner alone")
    ap.add_argument("--source", required=True, help="where it comes from")
    ap.add_argument("--licence", required=True)
    sub.add_parser("fetch", help="one step over the files asked for (exit 1 when one of them has a fault)")
    sub.add_parser("files", help="the files asked for, and where each one stands")
    wp = sub.add_parser("site", help="read a site of the list, page by page (exit 1 when it stopped before its end)")
    wp.add_argument("do", choices=("list", "preview", "run"), help="list and preview ask nothing and write nothing")
    wp.add_argument("name", nargs="?", help="its file's name in etl/sites, without .toml")
    mp = sub.add_parser("maps", help="cut the pieces of planets asked for in etl/maps (exit 1 when one has a fault)")
    mp.add_argument("names", nargs="*", metavar="NAME", help="all when none is named")
    a = p.parse_args(argv)
    try:
        if a.cmd in ("daily", "schedule"):
            return _daily(a, dt.datetime.now(dt.UTC).replace(microsecond=0))
        if getattr(a, "fiche", None):
            return _fiche(a.fiche, a.cmd, dt.datetime.now(dt.UTC).replace(microsecond=0))
        root = feed.common_root(os.environ.get(feed.ENV))
        if a.cmd == "wants":
            refs, faults = feed.read_wants(root, TOPIC)
            _print({"topic": TOPIC, "refs": refs, "faults": faults})
            return 0
        if a.cmd == "replay":
            _print(_replay(root, a.run))
            return 0
        now = dt.datetime.now(dt.UTC).replace(microsecond=0)
        if a.cmd == "files":
            _print(files.load(root))
            return 0
        if a.cmd == "maps":
            return _maps(root, a.names or maps.names(root), now)
        if a.cmd == "site":
            return _site(root, a, now)
        if a.cmd == "ask":
            return _ask(root, a, now)
        if a.cmd == "fetch":
            return _fetch(root, now, os.environ)
        if a.cmd == "lists":
            if unknown := set(a.topics) - set(lists.TOPICS):
                raise feed.SetupError(f"no list on {', '.join(sorted(unknown))}")
            said = lists.run(root, Live(root, now), now, tuple(a.topics) or lists.TOPICS)
            _print(said)
            return 1 if any("fault" in x for x in said["lists"].values()) else 0
        what = a.cmd if a.cmd in ("accounts", "vehicles") else "prices"
        if holder := fiche.held_by(root, what):
            raise feed.SetupError(f"the {what} of this folder come from the fiche {holder}: run it instead")
        if a.cmd == "accounts":
            said = accounts.run(root, Live(root, now), now, os.environ)
            _print(said)
            return 1 if accounts.failed(said) else 0
        if a.cmd == "vehicles":
            said = vehicles.run(root, Live(root, now), now)
            _print(said)
            return 1 if vehicles.failed(said) else 0
        report = run(root, Live(root, now), now, os.environ)
    except (feed.SetupError, FetchError, ValueError) as e:
        print(f"aqueduc: {e}", file=sys.stderr)
        return 2
    _print(report)
    return 0 if any(f["collected"] for f in report["feeds"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
