"""Sitadel, the State's lists of building and demolition permits: anyone may reuse them (docs/sources.md).

Three lists, one a kind of permit. Kept: the permits of a company or a public body, granted or begun for less than a
year, neither cancelled nor finished, above a size for the buildings. The lists give a person no name; their permits
are left out.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
from dataclasses import dataclass

from ..feed import stamp
from ..raw import FetchError
from .base import instant_of

API = "https://data.statistiques.developpement-durable.gouv.fr/dido/api/v1/datafiles"
YEAR = dt.timedelta(days=365)
YEARS = 4  # a permit is granted, and begun, some years after it was asked for
CANCELLED = "4"
COMMON = ("COMM", "DATE_REELLE_AUTORISATION", "DENOM_DEM", "SIREN_DEM", "ADR_NUM_TER", "ADR_LIBVOIE_TER",
          "ADR_LIEUDIT_TER", "ADR_LOCALITE_TER", "ADR_CODPOST_TER")
BUILDING = ("NUM_DAU", "ETAT_DAU", "DATE_REELLE_DOC", "DATE_REELLE_DAACT")


def _told_apart(same: list[dict]) -> list[dict]:
    """Two works may bear one number: the first keeps it, by date then place, the next are ``-2``, ``-3``..."""
    same.sort(key=lambda r: (r["granted"], r["address"], r["owner"], r["size"] or 0))
    for i, r in enumerate(same[1:], 2):
        r["entity_id"] += f"-{i}"
        r["record_id"] = r["record_id"].replace("@", f"-{i}@")
    return same


@dataclass(frozen=True)
class Permits:
    NAME: str
    file: str
    number: str
    state: str
    columns: tuple[str, ...]
    size: str = ""  # the column of what is built
    least: int = 0
    TOPIC: str = "dechets/chantiers"
    USAGE: str = "open"
    SOURCE: str = "SDES, Sitadel"
    FAMILY: str = "waste.worksite"

    def edition(self, web, now: dt.datetime) -> str:
        """The month of the last list published. The next one is announced before it may be read."""
        about = json.loads(web.get(f"{API}/{self.file}")[0])
        month = dt.date.fromisoformat(about["millesime"] + "-01")
        if instant_of(about["published"]) > now:
            month = (month - dt.timedelta(days=1)).replace(day=1)
        return f"{month:%Y-%m}"

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        years = ",".join(str(now.year - i) for i in range(YEARS))
        body, known = web.get(
            f"{API}/{self.file}/csv?millesime={last}&withColumnName=true&withColumnDescription=false"
            f"&withColumnUnit=false&AN_DEPOT=in:{years}&columns={','.join(COMMON + self.columns)}")
        rows = csv.DictReader(io.StringIO(body.decode("utf-8-sig")), delimiter=";")
        if missing := set(COMMON + self.columns) - set(rows.fieldnames or ()):
            raise FetchError(f"columns missing: {', '.join(sorted(missing))}")
        found: dict[str, list[dict]] = {}
        for r in rows:
            try:
                record = self._record(r, last, known)
            except ValueError:  # a date or a size that is not one: this permit is left out
                continue
            same = found.setdefault(record["entity_id"], []) if record and self.still(record, now) else None
            if same is not None and record not in same:
                same.append(record)
        return [r for same in found.values() for r in _told_apart(same)]

    def _record(self, r: dict, last: str, known: dt.datetime) -> dict | None:
        granted, begun = r["DATE_REELLE_AUTORISATION"], r.get("DATE_REELLE_DOC") or None
        if not (r["SIREN_DEM"] and r["DENOM_DEM"] and granted) or r[self.state] == CANCELLED:
            return None
        if r.get("DATE_REELLE_DAACT"):  # finished
            return None
        size = float(r[self.size] or 0) if self.size else None
        if size is not None and size < self.least:
            return None
        event = instant_of((begun or granted) + "T00:00:00Z")
        if event > known:  # a date typed wrong
            return None
        ref = f"{self.NAME}:{r[self.number]}"
        street = " ".join(filter(None, (r["ADR_NUM_TER"], r["ADR_LIBVOIE_TER"] or r["ADR_LIEUDIT_TER"])))
        return {"record_id": f"{ref}@{last}", "entity_id": ref, "source_family": self.FAMILY,
                "event_time": stamp(event), "available_time": stamp(known), "source": self.SOURCE, "usage": self.USAGE,
                "kind": self.NAME.removeprefix("sitadel-"), "owner": r["DENOM_DEM"], "siren": r["SIREN_DEM"],
                "address": street, "postcode": r["ADR_CODPOST_TER"], "town": r["ADR_LOCALITE_TER"],
                "commune": r["COMM"], "granted": granted, "begun": begun, "size": size}

    def still(self, record: dict, now: dt.datetime) -> bool:
        """Granted, or begun, for less than a year."""
        return (now - YEAR).date() <= instant_of(record["event_time"]).date()


DEMOLITION = Permits("sitadel-demolition", "1a9a2f0c-56fe-4e69-84a7-fbbda2121f02", "NUM_PD", "ETAT_PD",
                     ("NUM_PD", "ETAT_PD"))
PREMISES = Permits("sitadel-premises", "f8f0700f-806c-40a7-83b1-f21cf507e7c4", "NUM_DAU", "ETAT_DAU",
                   (*BUILDING, "SURF_LOC_CREEE"), "SURF_LOC_CREEE", 1000)
HOUSING = Permits("sitadel-housing", "8b35affb-55fc-4c1f-915b-7750f974446a", "NUM_DAU", "ETAT_DAU",
                  (*BUILDING, "NB_LGT_TOT_CREES"), "NB_LGT_TOT_CREES", 10)
