"""What Wikipedia, in English, says of a model: its infobox, and its table by year (docs/sources.md)."""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse

from .. import wikitext
from ..feed import stamp
from ..raw import FetchError
from .base import instant_of
from .sheets import Reader, Want, fold, number, sheet, value

LICENCE = "CC BY-SA 4.0"
PAGES = 10  # a model of five generations has as many pages, and one of its own
AGES = 35  # years
LONG = 200  # characters: a longer text is a paragraph, not a characteristic
KINDS = ("car", "motorcycle", "van", "truck", "bicycle", "boat", "train")

LENGTH = {"mm": 0.001, "cm": 0.01, "m": 1, "in": 0.0254, "ft": 0.3048}
MASS = {"kg": 1, "t": 1000, "lb": 0.45359237, "lbs": 0.45359237}
POWER = {"kw": 1, "hp": 0.745699872, "bhp": 0.745699872, "ps": 0.73549875}
TORQUE = {"nm": 1, "lbfft": 1.355817948, "lbft": 1.355817948, "ftlbf": 1.355817948, "ftlb": 1.355817948}
VOLUME = {"l": 1, "litres": 1, "liters": 1, "usgal": 3.785411784, "impgal": 4.54609, "gal": 0}
SPEED = {"km/h": 1, "mph": 1.609344}
SIZE = {"cc": 1, "cm3": 1}
AREA = {"m2": 1, "sqft": 0.09290304}
METRIC = {"mm", "cm", "m", "kg", "t", "kw", "nm", "l", "litres", "liters", "km/h", "cc", "cm3", "m2"}
TEXT, RATIO, RATIOS = "text", "ratio", "ratios"
# What the pages call each value, folded; ours; and the units it may be in.
NAMES = {
    "wheelbase": ("wheelbase", LENGTH), "length": ("length", LENGTH), "width": ("width", LENGTH),
    "height": ("height", LENGTH), "loa": ("length", LENGTH), "beam": ("width", LENGTH), "draft": ("draught", LENGTH),
    "lwl": ("waterline", LENGTH), "dryweight": ("mass_dry", MASS), "wetweight": ("mass_ready", MASS),
    "weight": ("mass_ready", MASS), "curbweight": ("mass_ready", MASS), "kerbweight": ("mass_ready", MASS),
    "hullweight": ("mass_empty", MASS), "power": ("power", POWER), "torque": ("torque", TORQUE),
    "topspeed": ("top_speed", SPEED), "fuelcapacity": ("tank", VOLUME), "enginetype": ("displacement", SIZE),
    "displacement": ("displacement", SIZE), "mainsailarea": ("mainsail_area", AREA),
    "totalsailarea": ("sail_area", AREA), "transmission": ("transmission", TEXT),
    "brakes": ("brakes", TEXT), "frontbrake": ("brake_front", TEXT), "frontbrakes": ("brake_front", TEXT),
    "rearbrake": ("brake_rear", TEXT), "rearbrakes": ("brake_rear", TEXT), "tires": ("tyres", TEXT),
    "tyres": ("tyres", TEXT), "fronttire": ("tyre_front", TEXT), "fronttyre": ("tyre_front", TEXT),
    "reartire": ("tyre_rear", TEXT), "reartyre": ("tyre_rear", TEXT), "primaryreduction": ("primary_ratio", RATIO),
    "primarydrive": ("primary_ratio", RATIO), "finalreduction": ("final_ratio", RATIO),
    "finaldriveratio": ("final_ratio", RATIO)}
SPEEDS = {"power": "power_speed", "torque": "torque_speed"}
DECIMAL = re.compile(r"(?<![\d/.])\d{1,2}\.\d{1,4}(?![\d/])")
GEAR = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)(?:gear)?$")
UNIT = re.compile(r"(?<![\w./])(\d[\d,]*(?:\.\d+)?)\s*([A-Za-z][A-Za-z./·⋅\-]*(?:\s(?:gal|ft|lb))?[23²³]?)")
AT = re.compile(r"^\s*(?:\([^()]*\)\s*)?@\s*([\d,]{3,7})\s*rpm")
MONTH = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
# « 1 November 2000 », « November 2000 », « November 1, 2000 »: the year alone counts.
DATE = re.compile(rf"\b(?:\d{{1,2}}\s+)?{MONTH}\.?\s+(?:\d{{1,2}},\s*)?(?=\d{{4}}\b)")
SAID = re.compile(r"\(([^()]*)\)")
YEARS = re.compile(r"\b((?:18|19|20)\d\d)\b(?:\s*(?:[-–—]|to)\s*((?:18|19|20)?\d\d\b|present|current|now))?", re.I)


def periods(text: str) -> list[tuple[int, int | None]]:
    """« 1999–2012, 2016–present »: each first and last year, None while it goes on."""
    out = []
    for first, last in YEARS.findall(DATE.sub("", text)):
        if last.isdigit() and len(last) == 4:
            end = max(int(last), int(first))
        elif last.isdigit():  # « 1999–02 » is 2002; « 1992 – 31 » is most often half a date
            end = int(first) + (int(last) - int(first)) % 100
            end = end if end - int(first) <= AGES else int(first)
        else:
            end = None if last else int(first)
        out.append((int(first), end))
    return out


def _of_year(text: str, year: int) -> tuple[int, int | None] | None:
    return next((p for p in periods(text) if p[0] <= year and (p[1] is None or year <= p[1])), None)


def _note(after: str, unit: str = "") -> str:
    """What the page adds in brackets to a value, but for the same value in other units: « (S) », « (rear wheel) »."""
    said = [" ".join(s.split()) for s in SAID.findall(after)]
    kept = [s for s in dict.fromkeys(said) if s and not re.match(r"[\d.,]+", s)]
    return "; ".join([*kept, *([] if not unit or unit in METRIC else [f"converted from {unit}"])])


def measures(name: str, units: dict[str, float], text: str) -> list[dict]:
    """Each measure of a cell, in our unit. When the page gives metric ones, the others only repeat them."""
    found = []
    for m in UNIT.finditer(text):
        unit = re.sub(r"[\s.·⋅\-]", "", m[2]).lower().replace("²", "2").replace("³", "3")
        if units.get(unit):
            found.append((m, unit))
    found = [f for f in found if f[1] in METRIC] or found
    out = []
    for i, (m, unit) in enumerate(found):
        after = text[m.end():found[i + 1][0].start() if i + 1 < len(found) else len(text)]
        worth = units[unit]
        got = number(m[1].replace(",", ""))
        note = _note(after, unit)
        digits = 3 if units is LENGTH or unit in METRIC else 1  # a figure the page gives in metric is kept as it is
        out.append(value(name, number(round(got * worth, digits)) if got else None, note=note))
        if name in SPEEDS and (at := AT.match(after)):
            out.append(value(SPEEDS[name], number(at[1].replace(",", "")), note=_note(after)))
    return [v for v in out if v]


def _values(label: str, markup: str) -> list[dict]:
    """The values of one line of a page."""
    if fold(label) not in NAMES:
        return []
    name, units = NAMES[fold(label)]
    text = wikitext.plain(markup)
    if units is TEXT:
        return [value(name, text)] if 1 < len(text) <= LONG else []
    if units is RATIO:
        got = DECIMAL.search(text)
        return [value(name, number(got[0]), note=text[got.end():].strip(" );,")[:LONG])] if got else []
    return measures(name, units, text)


def _ratio(text: str) -> float | int | None:
    """« 34/71 (2.088) » is 2.088: the ratio itself, not the teeth."""
    got = DECIMAL.search(text)
    return number(got[0]) if got else None


def by_year(table: list[list[str]], year: int) -> tuple[list[dict], tuple[int, int | None]] | None:
    """A table with a column a period of years: the values of this year's, and the period."""
    heads = [wikitext.plain(c) for c in table[0]] if table else []
    if len(heads) < 2 or not all(periods(h) for h in heads[1:]):
        return None
    column = next((i for i, h in enumerate(heads[1:], 1) if _of_year(h, year)), None)
    if column is None:
        return None
    values, gears = [], {}
    for row in (r for r in table[1:] if len(r) > column):
        label = wikitext.plain(row[0])
        if gear := GEAR.match(fold(label)):
            gears[int(gear[1])] = _ratio(wikitext.plain(row[column]))
        else:
            values += _values(label, row[column])
    if gears and list(gears) == list(range(1, len(gears) + 1)) and all(gears.values()):
        values += [value("ratios", list(gears.values())), value("gears", len(gears))]
    return values, _of_year(heads[column], year)


class Pages:
    NAME, KINDS, SOURCE, USAGE = "wikipedia", KINDS, "Wikipedia (en)", "open"
    SITE = "https://en.wikipedia.org/w/"

    def __init__(self, want: Want, reader: Reader) -> None:
        self._want, self._reader = want, reader

    def covers(self, now: dt.datetime) -> bool:
        return self._want.year <= now.year

    def edition(self, web, now: dt.datetime) -> str:
        """Once a month: a page changes often, a model's characteristics do not."""
        return stamp(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))

    def _is(self, title: str, box: dict[str, str]) -> bool:
        """Whether a page is on this model, or on the one it is a version of: « SV650 » for the SV650S, not « C3 » for
        the C3 Aircross."""
        w = self._want
        name = re.sub(r"\([^()]*\)", "", title)
        said, make, model = fold(name), fold(w.make), fold(w.model)
        if make not in said and not any(make in fold(wikitext.plain(v)) for v in box.values()):
            return False
        said = said.removeprefix(make)
        rest = model.removeprefix(said) if said and model.startswith(said) else None
        return rest is not None and (rest == "" or (len(rest) <= 3 and rest.isalpha()))

    def _spelt(self) -> str:
        """The model as the search is asked for it."""
        return self._want.model

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        w = self._want
        url = f"{self.SITE}api.php?" + urllib.parse.urlencode({
            "action": "query", "generator": "search", "gsrsearch": f"{w.make} {self._spelt()}".replace("-", " "),
            "gsrlimit": PAGES, "prop": "revisions", "rvprop": "content|timestamp|ids", "rvslots": "main",
            "format": "json", "formatversion": 2, "maxlag": 5})
        body, known = self._reader.get(web, url, pause=5)
        said = json.loads(body)
        if "error" in said:  # with a status of 200: too busy, most often
            raise FetchError(f"Wikipedia answers {fold(str(said['error'].get('code')))}", stop=True)
        pages = said.get("query", {}).get("pages", [])
        out = []
        for page in sorted(pages, key=lambda p: p["title"]):
            revision = page["revisions"][0]
            text = revision["slots"]["main"]["content"]
            box = wikitext.infobox(text)
            if self._is(page["title"], box):
                out += self._sheets(page["title"], revision, box, wikitext.tables(text), known)
        return out

    def _sheets(self, title: str, revision: dict, box: dict[str, str], tables: list, known: dt.datetime) -> list[dict]:
        w, made = self._want, wikitext.plain(box.get("production", "") or box.get("model_years", ""))
        years = _of_year(made, w.year)
        if made and periods(made) and not years:
            return []
        found = [("", [v for k, raw in box.items() for v in _values(k, raw)], years or (None, None))]
        for first, last, values in ((*got[1], got[0]) for t in tables if (got := by_year(t, w.year))):
            found.append((f", {first}" + ("" if first == last else f" to {last or 'now'}"), values, (first, last)))
        return [r for i, (what, values, span) in enumerate(found) if values and (r := sheet(
            w, self.NAME, source=self.SOURCE, licence=LICENCE,
            url=f"{self.SITE}index.php?oldid={int(revision['revid'])}", make=w.make,
            variant=title + what, key=f"{title}/{i}", event=stamp(instant_of(revision["timestamp"])), known=known,
            years=span, values=values))]
