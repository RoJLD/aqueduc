"""aqueduc run | replay RUN | wants: one collection for the apps that delegate theirs."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import feed
from .raw import FetchError, Live, Replay
from .run import TOPIC, collect, run


def _print(body: object) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(body, ensure_ascii=False, indent=2))


def _replay(root, name: str) -> dict:
    """What a former run gives when it is read again: printed, never written over the feeds in place."""
    web = Replay(root, name)
    now = dt.datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.UTC)
    records, report = collect(root, web, now, {})
    return {**report, "records": records}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aqueduc", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="collect once and write the feeds (exit 1 when nothing could be collected)")
    rp = sub.add_parser("replay", help="read a former run's raw copies again, without the network; writes nothing")
    rp.add_argument("run", help="the run, such as 20261226T060000Z")
    sub.add_parser("wants", help="what the apps ask for")
    a = p.parse_args(argv)
    try:
        root = feed.common_root(os.environ.get(feed.ENV))
        if a.cmd == "wants":
            refs, faults = feed.read_wants(root, TOPIC)
            _print({"topic": TOPIC, "refs": refs, "faults": faults})
            return 0
        if a.cmd == "replay":
            _print(_replay(root, a.run))
            return 0
        now = dt.datetime.now(dt.UTC).replace(microsecond=0)
        report = run(root, Live(root, now), now, os.environ)
    except (feed.SetupError, FetchError, ValueError) as e:
        print(f"aqueduc: {e}", file=sys.stderr)
        return 2
    _print(report)
    return 0 if any(f["collected"] for f in report["feeds"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
