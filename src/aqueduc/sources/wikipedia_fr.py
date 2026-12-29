"""What Wikipedia, in French, says of a motorcycle: its infobox, most often without units (docs/sources.md)."""

from __future__ import annotations

import datetime as dt
import re

from .. import wikitext
from ..feed import stamp
from . import wikipedia
from .base import instant_of
from .sheets import fold, number, sheet, value

CH, MKG = 0.73549875, 9.80665
TURN = 9549.3  # kW x TURN / rpm = Nm
# The infobox's name; ours; its unit as pages write it, when they do; and what it is worth in ours.
FIGURES = {
    "cylindrée": ("displacement", "cm3", 1), "empattement": ("wheelbase", "mm", 0.001),
    "poids à sec": ("mass_dry", "kg", 1), "réservoir": ("tank", "l|litres", 1),
    "vitesse maximale": ("top_speed", "km/h", 1), "boîte de vitesses": ("gears", "vitesses|rapports", 1)}
TEXTS = {"frein avant": "brake_front", "frein arrière": "brake_rear", "roue avant": "tyre_front",
         "roue arrière": "tyre_rear", "transmission": "transmission"}


def _figure(markup: str, unit: str) -> float | int | None:
    """« 1440 », « 1 440 mm », « 9L dont 1,5L de réserve »: the figure, unless it has another unit or is one of two."""
    text = wikitext.plain(markup).lower().replace("³", "3").replace("\u202f", " ")
    m = re.match(r"\d{1,3}(?: \d{3})+(?!\d)|\d+(?:[.,]\d+)?", text)
    if not m:
        return None
    after = text[m.end():].strip()
    rest = re.sub(rf"^(?:{unit})(?![a-z\d])", "", after).strip()
    if (rest == after and after[:1].isalpha()) or re.match(r"[-–/]|(?:à|ou)\b", rest):
        return None
    return number(m[0].replace(" ", ""))


def _engine(box: dict[str, str]) -> list[dict | None]:
    """The power, in French horsepower, and the torque: its unit is not said, the power tells which of the two it is."""
    power, at = _figure(box.get("puissance", ""), "ch|cv"), _figure(box.get("régime puissance", ""), "tr/min")
    torque, low = _figure(box.get("couple", ""), "mkg|m.kg|nm|n m"), _figure(box.get("régime couple", ""), "tr/min")
    if not power:
        return []
    kw = power * CH
    out = [value("power", number(round(kw, 1)), note="converted from ch"), value("power_speed", at)]
    if torque and at and low:
        for worth, note in ((1, ""), (MKG, "converted from m·kg")):
            nm = torque * worth
            # The torque at the most power is not above the most torque, whose own power is not above the most power.
            if kw * TURN / at <= nm * 1.05 and nm * low / TURN <= kw * 1.05:
                out += [value("torque", number(round(nm, 1)), note=note), value("torque_speed", low)]
    return out


def _parts(text: str) -> list[str]:
    return sorted(re.findall(r"[a-z]+|\d+", fold(text)))


class Pages(wikipedia.Pages):
    NAME, KINDS, SOURCE, USAGE = "wikipedia-fr", ("motorcycle",), "Wikipedia (fr)", "open"
    SITE = "https://fr.wikipedia.org/w/"

    def _spelt(self) -> str:
        """« nx125 » finds nothing there; « nx 125 » finds « Honda NX 125 Transcity »."""
        return " ".join(re.findall(r"[a-z]+|[\d.]+", self._want.model))

    def _is(self, title: str, box: dict[str, str]) -> bool:
        """By the page's title or the infobox's name, in any order: « Ducati 620 Monster » is a Monster 620. A word may
        follow, as in « NX 125 Transcity »: the page's title is kept with its values."""
        w = self._want
        for name in (re.sub(r"\([^()]*\)", "", title), wikitext.plain(box.get("nom", ""))):
            said = fold(name)
            if not said.startswith(fold(w.make)):
                continue
            said = said.removeprefix(fold(w.make))
            if _parts(said) == _parts(w.model) or re.fullmatch(rf"{re.escape(fold(w.model))}[a-z]{{4,}}", said):
                return True
        return super()._is(title, box)

    def _sheets(self, title: str, revision: dict, box: dict[str, str], tables: list, known: dt.datetime) -> list[dict]:
        w, made = self._want, wikitext.plain(box.get("années de production", ""))
        made = re.sub(r"\bdepuis\s+(\d{4})", r"\1-present", re.sub(r"(?<=\d)\s+à\s+", "-", made))
        years = wikipedia._of_year(made, w.year)
        if not years:  # a name was used for several models: without the years, nothing says which
            return []
        values = _engine(box)
        for label, (name, unit, worth) in FIGURES.items():
            got = _figure(box.get(label, ""), unit)
            values.append(value(name, number(got * worth) if got else None))
        for label, name in TEXTS.items():
            text = wikitext.plain(box.get(label, ""))
            values.append(value(name, text if 1 < len(text) <= wikipedia.LONG else None))
        r = sheet(w, self.NAME, source=self.SOURCE, licence=wikipedia.LICENCE,
                  url=f"{self.SITE}index.php?oldid={int(revision['revid'])}", make=w.make, variant=title, key=title,
                  event=stamp(instant_of(revision["timestamp"])), known=known, years=years,
                  values=[v for v in values if v])
        return [r] if r else []
