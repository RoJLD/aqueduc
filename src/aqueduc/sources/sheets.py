"""What the sources on vehicles share: which vehicle is wanted, and what one source says of it, value by value."""

from __future__ import annotations

import datetime as dt
import math
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..feed import stamp
from ..raw import FetchError, site

TOPIC = "vehicules/fiches"
FAMILY = "vehicle.sheet"
KINDS = ("car", "motorcycle", "van", "truck", "bicycle", "boat", "plane", "train")
REF = re.compile(rf"^({'|'.join(KINDS)}):([a-z0-9-]+)/([a-z0-9.-]+)/(\d{{4}})(?:/(\d{{1,4}})kW)?$")
NEAR = 1.5  # kW: a power is rounded differently from one source to the next
# Every value a sheet may hold, and its one unit. Characteristics, then what was measured on the road.
UNITS = {
    "mass_dry": "kg", "mass_empty": "kg", "mass_ready": "kg", "mass_running": "kg", "mass_most": "kg",
    "mass_landing": "kg", "engine": "", "engines": "", "wingspan": "m", "rotor_diameter": "m", "approach_speed": "km/h",
    "power": "kW", "power_speed": "rpm", "torque": "Nm", "torque_speed": "rpm", "displacement": "cm3", "cylinders": "",
    "energy": "", "gearbox": "", "gears": "", "ratios": "", "primary_ratio": "", "final_ratio": "", "wheelbase": "m",
    "length": "m", "width": "m", "height": "m", "seats": "", "tyre_front": "", "tyre_rear": "", "brake_front": "",
    "brake_rear": "", "tyres": "", "brakes": "", "transmission": "", "tank": "l", "draught": "m", "waterline": "m",
    "sail_area": "m2", "mainsail_area": "m2", "drag": "", "frontal_area": "m2",
    "top_speed": "km/h", "time_to_100": "s", "stop_from_100": "m", "co2": "g/km", "consumption_urban": "l/100km",
    "consumption_road": "l/100km", "consumption_mixed": "l/100km"}
STATUS = ("published", "computed")


def fold(raw: str) -> str:
    """Small letters and figures alone: « SV 650-S » is « sv650s »."""
    plain = unicodedata.normalize("NFKD", raw)
    return "".join(c for c in plain.lower() if c.isascii() and c.isalnum())


def number(raw: object) -> float | int | None:
    """A positive number, or None: a doubtful one is left out."""
    try:
        got = round(float(str(raw).replace(",", ".")), 3)
    except ValueError:
        return None
    if not math.isfinite(got) or got <= 0:
        return None
    return int(got) if got == int(got) else got


@dataclass(frozen=True)
class Want:
    ref: str
    kind: str
    make: str
    model: str
    year: int
    power: int | None = None

    def names(self, text: str) -> bool:
        """Whether a source's words begin with this model: « MONDEO III 5P » does for mondeo, « 1475 » not for 147."""
        words = re.findall(r"[^\W_]+", text)
        if words and fold(words[0]) == fold(self.make):
            words = words[1:]
        return any(fold("".join(words[:n])) == fold(self.model) for n in range(1, len(words) + 1))


def want(ref: str) -> Want | None:
    m = REF.match(ref)
    return Want(ref, m[1], m[2], m[3], int(m[4]), int(m[5]) if m[5] else None) if m else None


class Reader:
    """The sources for one run: each address asked once, and a host that refuses is asked nothing more.

    ``wants``: all the vehicles of the run, for a source that is read once for them all.
    """

    def __init__(self, wants: Sequence[Want] = ()) -> None:
        self.wants = tuple(wants)
        self._got: dict[str, tuple[bytes, dt.datetime]] = {}
        self._made: dict[str, object] = {}
        self._stopped: dict[str, FetchError] = {}

    def get(self, web, url: str, clean=None, pause: float = 0.5, sift=None) -> tuple[bytes, dt.datetime]:
        host = site(url.split("/")[2])
        if host in self._stopped:
            raise self._stopped[host]
        if url not in self._got:
            try:
                self._got[url] = web.get(url, pause=pause, clean=clean, sift=sift)
            except FetchError as e:
                if e.stop:
                    self._stopped[host] = e
                raise
        return self._got[url]

    def once[T](self, key: str, make: Callable[[], T]) -> T:
        """What is worked out of a large answer, kept for the other vehicles of the run."""
        if key not in self._made:
            self._made[key] = make()
        return self._made[key]


def value(name: str, got: float | int | str | list | None, *, note: str = "", status: str = "published",
          count: int | None = None) -> dict | None:
    """One value with its unit, or None. ``count``: how many vehicles of a register say it."""
    if name not in UNITS or status not in STATUS:
        raise KeyError(name)
    if got is None or got == "":
        return None
    return {"name": name, "value": got, "unit": UNITS[name], "status": status, **({"note": note} if note else {}),
            **({"count": count} if count else {})}


def sheet(w: Want, by: str, *, source: str, licence: str, url: str, make: str, variant: str, key: str, event: str,
          known: dt.datetime, years: tuple[int | None, int | None], values: list[dict],
          strict: bool = True) -> dict | None:
    """What one source says of one variant, or None when it is of another power than the one asked for.

    ``strict``: false when the source has already told the powers apart.

    Two values of one name both stay: the source gives both.
    """
    kept: list[dict] = []
    for v in values:
        if v not in kept:
            kept.append(v)
    powers = [v["value"] for v in kept if v["name"] == "power"]
    if not kept or (strict and w.power and powers and all(abs(p - w.power) > NEAR for p in powers)):
        return None
    entity = f"{w.ref}:{by}"
    return {"record_id": f"{entity}/{fold(key)}@{event}", "entity_id": entity, "source_family": FAMILY,
            "event_time": event, "available_time": stamp(known), "source": source, "usage": "open", "ref": w.ref,
            "licence": licence, "url": url, "kind": w.kind, "make": make, "model": w.model, "year": w.year,
            "variant": variant, "year_from": years[0], "year_to": years[1], "values": kept}
