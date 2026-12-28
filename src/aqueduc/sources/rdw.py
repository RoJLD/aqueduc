"""The Dutch register of vehicles, counted by model (docs/sources.md).

The register counts the vehicles that share a value; no line of one vehicle, and no number plate, is ever asked for.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
from collections import Counter

from ..feed import stamp
from ..raw import FetchError
from .sheets import NEAR, Reader, Want, fold, number, sheet, value

API = "https://opendata.rdw.nl/resource/m9d7-ebf2.json"
PAGE = "https://opendata.rdw.nl/d/m9d7-ebf2"
ROWS = 20000
ENOUGH = 5            # vehicles: with fewer, the years around are asked for too
AROUND = (0, 1, 3, 5)
RARE = 0.05           # a value, or a name, that fewer give is most often a slip or an altered vehicle
SORT = {"car": "Personenauto", "motorcycle": "Motorfiets", "van": "Bedrijfsauto", "truck": "Bedrijfsauto"}
EMPTY = "as registered"
READY = "worked out by the register from the empty mass"
POWER = "worked out from the register's kW per kg, which has two decimals"
# The register's column, ours, what one unit of it is worth, and what to say of it.
COLUMNS = (
    ("massa_ledig_voertuig", "mass_empty", 1, "published", EMPTY),
    ("massa_rijklaar", "mass_ready", 1, "computed", READY),
    ("toegestane_maximum_massa_voertuig", "mass_most", 1, "published", ""),
    ("cilinderinhoud", "displacement", 1, "published", ""),
    ("aantal_cilinders", "cylinders", 1, "published", ""),
    ("wielbasis", "wheelbase", 0.01, "published", ""),
    ("lengte", "length", 0.01, "published", ""),
    ("breedte", "width", 0.01, "published", ""),
    ("hoogte_voertuig", "height", 0.01, "published", ""),
    ("aantal_zitplaatsen", "seats", 1, "published", ""),
    ("maximale_constructiesnelheid", "top_speed", 1, "published", "by construction"))
RATIO = "vermogen_massarijklaar"
STEP = 0.005   # half of its last decimal
LOOSE = 2      # kW: a heavy vehicle's power would be known less well than this, and is not given


def _power(line: dict) -> float | int | None:
    """What the register's ratio makes of the power: within 1 kW for a motorcycle, 8 for a car."""
    ratio, mass = number(line.get(RATIO)), number(line.get("massa_rijklaar"))
    return number(round(ratio * mass, 1)) if ratio and mass else None


class Register:
    NAME, KINDS, SOURCE, USAGE = "rdw", tuple(SORT), "RDW, Open Data", "open"

    def __init__(self, want: Want, reader: Reader) -> None:
        self._want, self._reader = want, reader

    def covers(self, now: dt.datetime) -> bool:
        return self._want.year <= now.year

    def edition(self, web, now: dt.datetime) -> str:
        """The register changes each day, a model's characteristics do not: once a month is enough."""
        return stamp(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))

    def _query(self, around: int) -> str:
        w = self._want
        columns = ",".join(["handelsbenaming", *(c[0] for c in COLUMNS), RATIO])
        like = "%".join(["", *re.findall(r"[a-z]+|\d+", w.model), ""]).upper()
        return (f"select {columns},count(*) as n where merk='{w.make.replace('-', ' ').upper()}' "
                f"and voertuigsoort='{SORT[w.kind]}' and upper(handelsbenaming) like '{like}' "
                f"and datum_eerste_toelating between {w.year - around}0101 and {w.year + around}1231 "
                f"group by {columns} order by n desc limit {ROWS}")

    def _lines(self, web) -> tuple[list[dict], dt.datetime, int]:
        """The model's lines in its year, or in the years around when it is rare."""
        for around in AROUND:
            url = f"{API}?" + urllib.parse.urlencode({"$query": self._query(around)})
            body, known = self._reader.get(web, url, pause=1)
            lines = json.loads(body)
            if len(lines) >= ROWS:
                raise FetchError("more than the register gives at once: name the model more closely")
            lines = [x for x in lines if self._want.names(x.get("handelsbenaming", "")) and self._mine(x)]
            if sum(int(x["n"]) for x in lines) >= ENOUGH:
                break
        return lines, known, around

    def _mine(self, line: dict) -> bool:
        """Of the power asked for, as near as the register's two decimals tell it."""
        if not self._want.power:
            return True
        power = _power(line)
        return power is not None and abs(power - self._want.power) <= NEAR + float(line["massa_rijklaar"]) * STEP

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        lines, known, around = self._lines(web)
        total, w = sum(int(x["n"]) for x in lines), self._want
        names: dict[str, list[dict]] = {}
        for line in lines:  # a car's one name covers all its engines: they are told apart by their size
            size = "" if w.kind == "motorcycle" else f" {line.get('cilinderinhoud', '')} cm3"
            line["name"] = line["handelsbenaming"] + size
            names.setdefault(fold(line["name"]), []).append(line)
        return [r for key, same in sorted(names.items())
                if sum(int(x["n"]) for x in same) >= total * RARE and (r := sheet(
                    w, self.NAME, source=self.SOURCE, licence="Public domain", url=PAGE,
                    make=w.make.replace("-", " ").upper(), variant=same[0]["name"], key=key, event=last,
                    known=known, years=(w.year - around, w.year + around), values=self._values(same), strict=False))]

    def _values(self, lines: list[dict]) -> list[dict]:
        out = []
        for column, name, worth, status, note in COLUMNS:
            out += _counted([(number((number(x.get(column)) or 0) * worth), int(x["n"])) for x in lines],
                            name, status, note)
        sure = [x for x in lines if (number(x.get("massa_rijklaar")) or 0) * STEP <= LOOSE]
        return out + _counted([(_power(x), int(x["n"])) for x in sure], "power", "computed", POWER)


def _counted(seen: list[tuple], name: str, status: str, note: str) -> list[dict]:
    """Each value with how many vehicles give it, the most frequent first; the rare ones are left out."""
    counts: Counter = Counter()
    for got, n in seen:
        if got is not None:
            counts[got] += n
    least = sum(counts.values()) * RARE
    return [v for got, n in counts.most_common() if n >= least
            and (v := value(name, got, status=status, note=note, count=n))]
