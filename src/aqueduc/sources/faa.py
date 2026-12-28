"""The American civil aviation's list of types of aircraft (docs/sources.md)."""

from __future__ import annotations

import datetime as dt
import re

from .. import xlsx
from ..feed import stamp
from ..raw import FetchError
from .base import instant_of
from .sheets import Reader, Want, fold, number, sheet, value

URL = "https://www.faa.gov/airports/engineering/aircraft_char_database/aircraft_data"
PAGE = "https://www.faa.gov/airports/engineering/aircraft_char_database"
FEET, POUNDS, KNOTS = 0.3048, 0.45359237, 1.852
# The list's column, ours, what one unit of it is worth, and what to say of it.
COLUMNS = (
    ("Wingspan_ft_without_winglets_sharklets", "wingspan", FEET, "without winglets"),
    ("Wingspan_ft_with_winglets_sharklets", "wingspan", FEET, "with winglets"),
    ("Rotor_Diameter_ft", "rotor_diameter", FEET, ""),
    ("Length_ft", "length", FEET, ""),
    ("Tail_Height_at_OEW_ft", "height", FEET, "of the tail, empty"),
    ("Wheelbase_ft", "wheelbase", FEET, "main gear to nose gear"),
    ("MTOW_lb", "mass_most", POUNDS, "at take-off"),
    ("MALW_lb", "mass_landing", POUNDS, ""),
    ("Approach_Speed_knot", "approach_speed", KNOTS, "at the greatest landing mass"),
    ("Num_Engines", "engines", 1, ""))
ENGINE = {"Piston": "piston", "Turboprop": "turboprop", "Turboshaft": "turboshaft", "Jet": "jet",
          "Electric": "electric"}


class Types:
    NAME, KINDS, SOURCE, USAGE = "faa", ("plane",), "FAA, Aircraft Characteristics Database", "open"

    def __init__(self, want: Want, reader: Reader) -> None:
        self._want, self._reader = want, reader

    def covers(self, now: dt.datetime) -> bool:
        return True

    def _book(self, web) -> tuple[list[dict], str, dt.datetime]:
        body, known = self._reader.get(web, URL)
        lines, changed = self._reader.once(URL, lambda: _read(body))
        return lines, changed, known

    def edition(self, web, now: dt.datetime) -> str:
        return self._book(web)[1]

    def _is(self, line: dict) -> bool:
        """By its code (C172), or by words of its name in a row: 172 is in « Cessna Skyhawk 172/Cutlass »."""
        w = self._want
        if not fold(line["Manufacturer"]).startswith(fold(w.make)):
            return False
        words = [fold(x) for x in re.findall(r"[^\W_]+", line["Model_FAA"])]
        runs = {"".join(words[i:j]) for i in range(len(words)) for j in range(i + 1, len(words) + 1)}
        return fold(w.model) in runs | {fold(line["ICAO_Code"])}

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        lines, changed, known = self._book(web)
        return [r for line in lines if self._is(line) and (r := sheet(
            self._want, self.NAME, source=self.SOURCE, licence="Public domain (United States)", url=PAGE,
            make=line["Manufacturer"], variant=line["Model_FAA"], key=f"{line['ICAO_Code']}/{line['Model_FAA']}",
            event=changed, known=known, years=(None, None), values=_values(line)))]


def _read(body: bytes) -> tuple[list[dict], str]:
    try:
        sheets, changed = xlsx.read(body)
        titles, *rows = sheets[0]
        if not {"ICAO_Code", "Manufacturer", "Model_FAA", *(c[0] for c in COLUMNS)} <= set(titles):
            raise FetchError("the list's columns have other names")
        return [dict(zip(titles, r + [""] * (len(titles) - len(r)), strict=False)) for r in rows if any(r)], stamp(
            instant_of(changed))
    except (ValueError, IndexError, TypeError, AttributeError) as e:
        raise FetchError("the list is not a workbook that can be read") from e


def _values(line: dict) -> list[dict]:
    out = [value("engine", ENGINE.get(line.get("Physical_Class_Engine", "")))]
    for column, name, worth, note in COLUMNS:
        got = number(line[column])
        out.append(value(name, number(round(got * worth, 2 if worth == FEET else 0)) if got else None, note=note))
    return [v for v in out if v]
