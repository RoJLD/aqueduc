"""The Swiss type approvals: what a maker declared of each version of a car or a motorcycle (docs/sources.md).

One file a kind, of hundreds of megabytes: it is read as it comes, and only the lines of the makes wanted are kept.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from collections.abc import Callable, Iterator

from ..feed import stamp
from ..raw import MAX_BYTES, FetchError
from .sheets import NEAR, Reader, Want, fold, number, sheet, value

FOLDER = "https://opendata.astra.admin.ch/ivzod/4000-Typengenehmigungen_TAS/4300-Datensaetze/"
FILES = {"car": f"{FOLDER}TAS_automobile.csv", "motorcycle": f"{FOLDER}TAS_moto.csv"}
FIRST = 1995  # the older approvals are elsewhere, most of them as pictures
SHEETS = 60   # more of one model means that it was not named closely enough
RUNNING = "in running order: with its fluids and a driver of 75 kg"
APPROVED = "as approved"
# The register's columns, by our name, and what one unit of theirs is worth. Several: the least, the most.
SIZES = (
    ("displacement", 1, "", ("engineCapacity",)),
    ("cylinders", 1, "", ("numberOfCylinders",)),
    ("wheelbase", 0.001, "", ("axleSpacingMinimum12", "axleSpacingMaximum12")),
    ("length", 0.001, "", ("lengthMinimum", "lengthMaximum")),
    ("width", 0.001, "", ("widthMinimum", "widthMaximum")),
    ("height", 0.001, "", ("heightMinimum", "heightMaximum")),
    ("mass_running", 1, RUNNING, ("chMassOfTheVehicleInRunningOrderMinimum", "chMassOfTheVehicleInRunningOrderMaximum",
                                  "chEmptyWeightMinimum", "chEmptyWeightMaximum")),
    ("mass_most", 1, "", ("technicallyPermissibleMaximumLadenMassMinimum",
                          "technicallyPermissibleMaximumLadenMassMaximum",
                          "techPermMaxLadenMassMin", "techPermMaxLadenMassMax")),
    ("seats", 1, "", ("chNrOfSeatingPositionsMinimum", "chNrOfSeatingPositionsMaximum")),
    ("top_speed", 1, APPROVED, ("maximumSpeedFrom", "maximumSpeedTo", "maximumSpeedMechanicGearboxFrom",
                                "maximumSpeedMechanicGearboxTo", "maximumSpeedAutomaticGearboxFrom",
                                "maximumSpeedAutomaticGearboxTo")))
POWER, TORQUE = "maximumNetPower", "maximumTorque"
SPEEDS = (("power_speed", "engineSpeedMaximumNetPower"), ("torque_speed", "engineSpeedMaximumTorque"))
GEARS = tuple(f"gearboxEmissions{n}.chGearboxType" for n in range(1, 5))
NEEDED = ("chTypeApprovalNumber", "makeName", "commercialName", "type", "dateOfApproval", POWER, TORQUE)
COLUMNS = (*NEEDED, "dateOfApprovalExpiry", "chNrOfDoors", "chVehicleBodyFormCode", "chFuelType", "mainBrakeType",
           "secondaryBrakeType", "chTyreRims", *GEARS, *(c for _, c in SPEEDS), *(c for s in SIZES for c in s[3]))
ENERGY = {"B": "petrol", "D": "diesel", "E": "electric", "C": "petrol+electric", "F": "diesel+electric"}
GEARBOX = {"m": "manual", "a": "automatic"}
AXLE = re.compile(r"\br(AV|AR)\b")
INITIAL = re.compile(r"\b((\w)\w* )\2(?=\d)")  # « Monster M620 » is an M620, and a Monster 620
TYRE = re.compile(r"\d[^;]*?[-/xR]\s?\d")
SIDE = re.compile(r"^(AV|AR)\s*=\s*(.*)$")


def only(makes: frozenset[str]) -> Callable[[io.BufferedIOBase], bytes]:
    """What is kept of the answer as it comes: the makes wanted, and the columns that are read."""
    def sift(answer: io.BufferedIOBase) -> bytes:
        out = io.StringIO(newline="")
        kept = csv.writer(out, delimiter=";")
        try:
            lines = csv.reader(io.TextIOWrapper(answer, encoding="utf-8-sig", newline=""), delimiter=";")
            head = next(lines, [])
            if missing := [c for c in NEEDED if c not in head]:
                raise FetchError(f"the approvals have no column {missing[0]}")
            at = [head.index(c) for c in COLUMNS if c in head]
            make = head.index("makeName")
            kept.writerow([head[i] for i in at])
            for line in lines:
                if len(line) == len(head) and fold(line[make]) in makes:
                    kept.writerow([line[i] for i in at])
                    if out.tell() > MAX_BYTES:
                        raise FetchError(f"more than {MAX_BYTES} bytes for these makes")
        except (csv.Error, UnicodeDecodeError) as e:
            raise FetchError(f"the approvals are not as they were: {type(e).__name__}") from None
        return out.getvalue().encode()
    return sift


def _all(line: dict, columns: tuple[str, ...], worth: float = 1) -> Iterator[float | int]:
    for c in columns:
        got = number(line.get(c))
        if got is not None and (got := number(got * worth)) is not None:
            yield got


def _plain(text: str) -> str:
    return " ".join(text.split())


def _brakes(line: dict) -> Iterator[tuple[str, str]]:
    """« hydr., 1 disque percé, sur rAV »: rAV is the front wheel, rAR the rear one; any other text stays whole."""
    text = "\n".join(line.get(c, "") for c in ("mainBrakeType", "secondaryBrakeType"))
    if not AXLE.search(text):  # a car: the second column only says that there are two circuits
        yield "brakes", _plain(line.get("mainBrakeType", ""))
        return
    for part in re.sub(r"\n(?=\s*(?:sur |s\. |\())", " ", text).split("\n"):
        wheels = set(AXLE.findall(part))
        said = _plain(part)
        if len(wheels) == 1:
            said = re.sub(r"^rA[VR]\s*=\s*|,?\s*\bs(?:ur|\.) rA[VR]\b", "", said).strip(" ,;")
        yield {("AV",): "brake_front", ("AR",): "brake_rear"}.get(tuple(wheels), "brakes"), said


def _tyres(line: dict) -> Iterator[tuple[str, str]]:
    """« AV= 120/60ZR17 (55W);  MT3.50x17 »: the tyre, then its rim, which is left out."""
    for part in re.split(r"\n|\s/\s", line.get("chTyreRims", "")):
        m = SIDE.match(part.strip())
        said = _plain((m[2] if m else part).split(";")[0])
        if TYRE.match(said):  # else a remark, such as the least index
            yield {"AV": "tyre_front", "AR": "tyre_rear"}[m[1]] if m else "tyres", said


def _gears(line: dict) -> Iterator[dict | None]:
    """« m6 » is manual with six gears, « a8 » automatic, « m7a » shifts by itself without being one, « s » has none."""
    for c in GEARS:
        code = line.get(c, "")
        if m := re.fullmatch(r"([ma])(\d+)(a?)", code):
            yield value("gearbox", "automated manual" if m[1] == "m" and m[3] else GEARBOX[m[1]])
            yield value("gears", number(m[2]))
        elif code == "s":
            yield value("gearbox", "continuous")


def _values(line: dict) -> Iterator[dict | None]:
    yield value("energy", ENERGY.get(line.get("chFuelType", "")))
    for name, column in (("power", POWER), ("torque", TORQUE)):
        yield value(name, number(line.get(column)))
    for name, column in SPEEDS:
        yield value(name, number(line.get(column)))
    yield from _gears(line)
    for name, worth, note, columns in SIZES:
        for got in _all(line, columns, worth):
            yield value(name, got, note=note)
    for name, said in (*_tyres(line), *_brakes(line)):
        yield value(name, said)


def _type(line: dict) -> str:
    """The maker's own type, without the engine's code that older lines add to it."""
    return _plain(re.split(r"\s+/|\s+moteur", line["type"])[0])


def _variant(line: dict) -> str:
    """« Mondeo 2.0 TDCi, type B4Y, 4 doors »."""
    doors = line.get("chNrOfDoors", "")
    if not doors and (m := re.search(r"(\d) portes", line["type"])):
        doors = m[1]
    if "+" in doors:  # « 4+1 »: the tailgate counts
        doors = str(sum(int(n) for n in re.findall(r"\d+", doors)))
    estate = "estate" if line.get("chVehicleBodyFormCode") == "161" else ""
    return ", ".join(x for x in (_plain(line["commercialName"]), f"type {_type(line)}", estate,
                                 f"{doors} doors" if doors else "") if x)


class Approvals:
    NAME, KINDS, SOURCE, USAGE = "astra", tuple(FILES), "ASTRA, Swiss type approvals", "open"

    def __init__(self, want: Want, reader: Reader) -> None:
        self._want, self._reader = want, reader

    def covers(self, now: dt.datetime) -> bool:
        return FIRST <= self._want.year <= now.year

    def edition(self, web, now: dt.datetime) -> str:
        """The files are written again each month."""
        return stamp(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))

    def _lines(self, web) -> tuple[dict[str, list[dict]], dt.datetime]:
        """The makes of all the vehicles of the run, read in one go."""
        kind = self._want.kind
        makes = frozenset(fold(w.make) for w in (*self._reader.wants, self._want) if w.kind == kind)
        body, known = self._reader.get(web, FILES[kind], sift=only(makes))

        def sort() -> dict[str, list[dict]]:
            by: dict[str, list[dict]] = {}
            for line in csv.DictReader(io.StringIO(body.decode(), newline=""), delimiter=";"):
                by.setdefault(fold(line["makeName"]), []).append(line)
            return by
        return self._reader.once(FILES[kind], sort), known

    def _mine(self, line: dict) -> bool:
        """Of the model, approved in its year, and of the power asked for."""
        w, name, power = self._want, line["commercialName"], number(line[POWER])
        until = line.get("dateOfApprovalExpiry", "")[:4] or "9999"
        return (line["dateOfApproval"][:4] <= str(w.year) <= until
                and any(w.names(n) for n in (name, name.partition(" ")[2], INITIAL.sub(r"\1", name)))
                and (not w.power or (power is not None and abs(power - w.power) <= NEAR)))

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        w = self._want
        lines, known = self._lines(web)
        same: dict[tuple, list[dict]] = {}
        for line in lines.get(fold(w.make), []):
            if self._mine(line):
                same.setdefault((_variant(line), line[POWER]), []).append(line)
        if len(same) > SHEETS:
            raise FetchError(f"{len(same)} versions approved: name the model or its power more closely")
        return [r for (variant, power), some in sorted(same.items())
                if (r := self._sheet(variant, power, some, known, last))]

    def _sheet(self, variant: str, power: str, lines: list[dict], known: dt.datetime, last: str) -> dict | None:
        """One version, with the numbers of its approvals so that each value can be found again."""
        numbers = sorted({x["chTypeApprovalNumber"] for x in lines})
        shown = ", ".join(numbers[:4]) + (f" and {len(numbers) - 4} more" if numbers[4:] else "")
        ends = [x.get("dateOfApprovalExpiry", "")[:4] for x in lines]
        return sheet(self._want, self.NAME, source=self.SOURCE, licence="Open government data (EMBAG, art. 10)",
                     url=FILES[self._want.kind], make=lines[0]["makeName"], variant=f"{variant} (approval {shown})",
                     key=f"{variant} {power}", event=last, known=known, strict=False,
                     years=(min(int(x["dateOfApproval"][:4]) for x in lines), int(max(ends)) if all(ends) else None),
                     values=[v for x in lines for v in _values(x) if v])
