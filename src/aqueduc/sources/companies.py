"""The companies of the waste trades, from the State's company search: anyone may reuse it (docs/sources.md).

Asked without its directors (``minimal``). Sole traders, and those who refused that their data be given out, are left
out before anything is written.
"""

from __future__ import annotations

import datetime as dt
import json
import re

from ..feed import stamp
from ..raw import FetchError
from .base import ask, enough, position, week

NAME = "company"
TOPIC = "dechets/entreprises"
USAGE = "open"
SOURCE = "Insee, Sirene, par l'API Recherche d'entreprises"
FAMILY = "waste.company"
TRADES = {"38.11Z": "collection", "38.21Z": "treatment", "38.32Z": "recovery", "43.11Z": "demolition"}
URL = ("https://recherche-entreprises.api.gouv.fr/search?activite_principale={trade}&etat_administratif=A"
       "&est_entrepreneur_individuel=false&minimal=true&include=siege&per_page=25&page={page}")
MAX_PAGES = 400  # the search gives 10,000 companies at most
KEPT = ("siren", "nom_raison_sociale", "nature_juridique", "activite_principale", "date_creation",
        "nombre_etablissements_ouverts", "opposition_diffusion_commerciale")
SEAT = ("siret", "adresse", "code_postal", "libelle_commune", "commune", "longitude", "latitude")


def _given_out(r: dict) -> bool:
    """A company, not a person (legal form 1), that lets its data be given out."""
    return (r["statut_diffusion"] == "O" and r["siege"]["statut_diffusion_etablissement"] == "O"
            and bool(r["nom_raison_sociale"]) and not str(r["nature_juridique"] or "1").startswith("1"))


def _clean(body: bytes) -> bytes:
    page = json.loads(body)
    kept = [{**{k: r.get(k) for k in KEPT}, "siege": {k: r["siege"].get(k) for k in SEAT}}
            for r in page["results"] if _given_out(r)]
    for r in kept:  # « CHEZ » is followed by the name of who lives there
        r["siege"]["adresse"] = re.sub(r"^CHEZ (\D+)(?=\d)|^CHEZ .*", "", r["siege"]["adresse"] or "")
    return json.dumps({"total_results": page["total_results"], "total_pages": page["total_pages"],
                       "read": len(page["results"]), "results": kept}, ensure_ascii=False).encode()


def edition(web, now: dt.datetime) -> str:
    return week(now)


def collect(web, now: dt.datetime, last: str) -> list[dict]:
    found: dict[str, dict] = {}
    for trade, kind in TRADES.items():
        number, pages, read = 1, 1, 0
        while number <= pages:
            body, known = ask(web, URL.format(trade=trade, page=number), 0.25, _clean)
            page = json.loads(body)
            pages = page["total_pages"]
            if pages > MAX_PAGES:
                raise FetchError(f"{trade}: more companies than the search gives")
            read += page["read"]
            for r in page["results"]:
                record = _record(r, kind, last, known)
                found.setdefault(record["entity_id"], record)
            number += 1
        enough(read, page["total_results"])
    return list(found.values())


def _record(r: dict, kind: str, last: str, known: dt.datetime) -> dict:
    ref, seat = f"{NAME}:{r['siren']}", r["siege"]
    return {"record_id": f"{ref}@{last}", "entity_id": ref, "source_family": FAMILY, "event_time": stamp(known),
            "available_time": stamp(known), "source": SOURCE, "usage": USAGE, "siren": r["siren"],
            "siret": seat["siret"], "name": r["nom_raison_sociale"], "kind": kind, "naf": r["activite_principale"],
            "address": seat["adresse"], "postcode": seat["code_postal"], "town": seat["libelle_commune"],
            "commune": seat["commune"], **position(seat["longitude"], seat["latitude"]),
            "created": r["date_creation"], "open_establishments": r["nombre_etablissements_ouverts"],
            "no_prospecting": r["opposition_diffusion_commerciale"]}


def still(record: dict, now: dt.datetime) -> bool:
    return True
