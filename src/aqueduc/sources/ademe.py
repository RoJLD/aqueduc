"""ADEME's list of the waste services open in France (SINOE): anyone may reuse it (docs/sources.md)."""

from __future__ import annotations

import datetime as dt
import json

from ..feed import stamp
from ..raw import FetchError
from .base import instant_of, position

NAME = "sinoe"
TOPIC = "dechets/sites"
USAGE = "open"
SOURCE = "ADEME, SINOE"
FAMILY = "waste.site"
SET = "https://data.ademe.fr/data-fair/api/v1/datasets/33-qbzxhjapbzzaqx2jfnd49"
# Asked by name: the list also holds columns no app needs.
COLUMNS = ("code_service", "libelle_service", "libelle_type_service", "gps_adresse", "adresse", "commune",
           "code_departement", "longitude", "latitude", "qualite_coordonnees", "libelle_acteur_exploitant", "telephone",
           "date_ouverture", "date_fermeture")
LINES = f"{SET}/lines?size=5000&select={','.join(COLUMNS)}"
MAX_PAGES = 50


def edition(web, now: dt.datetime) -> str:
    """When the list last changed: it is not downloaded again before."""
    return stamp(instant_of(json.loads(web.get(SET)[0])["dataUpdatedAt"]))


def _day(raw: object) -> str | None:
    """A date of the list; its « no date » are 1900 and 2999."""
    day = str(raw or "")[:10]
    return day if "1901" <= day < "2900" else None


def collect(web, now: dt.datetime, last: str) -> list[dict]:
    rows: list[dict] = []
    url, total = LINES, None
    for _ in range(MAX_PAGES):
        body, known = web.get(url, pause=0.5)
        page = json.loads(body)
        total = page["total"] if total is None else total  # said on the first page alone
        rows += page["results"]
        url = page.get("next")
        if not url or not page["results"]:
            break
        if not url.startswith(SET + "/"):
            raise FetchError("the next page is not on the list's own address")
    if len(rows) != total:
        raise FetchError(f"{len(rows)} rows read, {total} announced")
    return [_record(r, last, known) for r in rows]


def _record(r: dict, last: str, known: dt.datetime) -> dict:
    ref = f"{NAME}:{r['code_service']}"
    return {"record_id": f"{ref}@{last}", "entity_id": ref, "source_family": FAMILY, "event_time": last,
            "available_time": stamp(known), "source": SOURCE, "usage": USAGE, "name": r.get("libelle_service") or "",
            "kind": r.get("libelle_type_service") or "", "operator": r.get("libelle_acteur_exploitant") or "",
            "phone": r.get("telephone") or "", "address": r.get("adresse") or "",
            "located_address": r.get("gps_adresse") or "", "town": r.get("commune") or "",
            "department": r.get("code_departement") or "",
            **position(r.get("longitude"), r.get("latitude")), "position_score": r.get("qualite_coordonnees"),
            "opened": _day(r.get("date_ouverture")), "closed": _day(r.get("date_fermeture"))}


def still(record: dict, now: dt.datetime) -> bool:
    return True
