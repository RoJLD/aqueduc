"""Géorisques, the classified installations that handle waste: anyone may reuse it (docs/sources.md).

Some are run by a person, and nothing in the answer says which. A name is kept when it says itself that it is a
company's or a public body's, or when its number is a public body's. A number found in the lists of companies gives
the name written there. Otherwise the name, the SIRET number and the address are left out before anything is written,
and the site stays with its place and its authorised volumes.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from functools import partial

from ..feed import stamp
from .base import ask, enough, instant_of, position, week

NAME = "icpe"
TOPIC = "dechets/installations"
USAGE = "open"
SOURCE = "Géorisques, installations classées"
FAMILY = "waste.installation"
RECALLS = ("dechets/entreprises", "transport/entreprises")  # lists of companies, without sole traders
# The headings of the French nomenclature on waste, and those of the European directive on emissions.
HEADINGS = ("2710,2711,2712,2713,2714,2715,2716,2717,2718,2719,2720,2730,2731,2740,2750,2751,2752,2760,2770,2771,2780,"
            "2781,2782,2790,2791,2792,2793,2794,2795,2797,2798,3510,3520,3531,3532,3540,3550,3560")
URL = ("https://www.georisques.gouv.fr/api/v1/installations_classees?page={page}&page_size=100&nomenclature="
       + HEADINGS)
MAX_PAGES = 300
KEPT = ("codeAIOT", "raisonSociale", "siret", "adresse1", "codePostal", "codeInsee", "commune", "longitude", "latitude",
        "regime", "etatActivite", "statutSeveso", "ied", "date_maj")
HEADING = ("numeroRubrique", "alinea", "regimeAutoriseAlinea", "quantiteTotale", "unite")
BODY = re.compile(
    r"\b(S\.?A\.?|S\.?A\.?S\.?U?|S\.?A\.?R\.?L|E\.?U\.?R\.?L|S\.?N\.?C|S\.?C\.?I|SCA|SCOP|SCIC|SICA|SCEA|EARL|GAEC|GIE|"
    r"SEML?|SPLA?|STE|SOCI[EÉ]T[EÉ]|COMPAGNIE|COOP[EÉ]RATIVE|ASSOCIATION|GROUPE|COMMUNE|COMMUNAUT[EÉ]|COM ?COM|MAIRIE|"
    r"VILLE|SYNDICAT|SI[CRV]TOM|S[IM]+[CR]?TOM|SYCTOM|SIVOM|SIVU|D[EÉ]PARTEMENT|M[EÉ]TROPOLE|AGGLO\w*|CONSEIL|R[EÉ]GIE|"
    r"CHU|HOPITAL|D[EÉ]CH[EÈ]T+[EÈ]RIES?|MINIST[EÈ]RE)(?!\w)|^CC ", re.I)
PERSON = re.compile(r"\b(MONSIEUR|MADAME|MADEMOISELLE|MME|MLLE|EI|EIRL)\b|^(M|MR)\b", re.I)


def is_body(name: str) -> bool:
    return bool(BODY.search(name)) and not PERSON.search(name)


def _name(name: str, siret: str, companies: dict[str, str]) -> str | None:
    """The name to give out, or none. The numbers of public bodies begin with 1 or 2."""
    if is_body(name) or (siret[:1] in ("1", "2") and name and not PERSON.search(name)):
        return name
    return companies.get(siret[:9])


def _clean(body: bytes, companies: dict[str, str]) -> bytes:
    page, kept = json.loads(body), []
    for r in page["data"]:
        site = {k: r.get(k) for k in KEPT}
        site["raisonSociale"] = _name(site["raisonSociale"] or "", str(site["siret"] or ""), companies)
        if not site["raisonSociale"]:
            site.update(raisonSociale=None, siret=None, adresse1=None)
        site["rubriques"] = [{k: h.get(k) for k in HEADING} for h in r.get("rubriques") or []
                             if str(h.get("numeroRubrique")) in HEADINGS.split(",")]
        kept.append(site)
    return json.dumps({"results": page["results"], "total_pages": page["total_pages"], "data": kept},
                      ensure_ascii=False).encode()


def edition(web, now: dt.datetime) -> str:
    return week(now)


def collect(web, now: dt.datetime, last: str, recalled: dict[str, list[dict]]) -> list[dict]:
    clean = partial(_clean, companies={r["siren"]: r["name"] for t in RECALLS for r in recalled.get(t, [])})
    found: dict[str, dict] = {}
    number, pages = 1, 1
    while number <= min(pages, MAX_PAGES):
        body, known = ask(web, URL.format(page=number), 0.25, clean)
        page = json.loads(body)
        pages = page["total_pages"]
        for r in page["data"]:
            record = _record(r, last, known)
            found[record["entity_id"]] = record
        number += 1
    enough(len(found), page["results"])
    return list(found.values())


def _amount(raw: object) -> float | None:
    """A volume of zero is one that was not written down."""
    return float(str(raw)) or None if raw is not None else None


def _record(r: dict, last: str, known: dt.datetime) -> dict:
    ref = f"{NAME}:{r['codeAIOT']}"
    day = (r["date_maj"] or "")[:10]
    event = min(instant_of(day + "T00:00:00Z"), known) if day else known
    return {"record_id": f"{ref}@{last}", "entity_id": ref, "source_family": FAMILY, "event_time": stamp(event),
            "available_time": stamp(known), "source": SOURCE, "usage": USAGE, "name": r["raisonSociale"],
            "siret": r["siret"], "address": r["adresse1"], "postcode": r["codePostal"], "town": r["commune"],
            "commune": r["codeInsee"], **position(r["longitude"], r["latitude"]), "regime": r["regime"],
            "state": r["etatActivite"], "seveso": r["statutSeveso"], "ied": r["ied"],
            "headings": [{"code": h["numeroRubrique"], "line": h["alinea"], "regime": h["regimeAutoriseAlinea"],
                          "amount": (amount := _amount(h["quantiteTotale"])), "unit": h["unite"] if amount else None}
                         for h in r["rubriques"]]}


def still(record: dict, now: dt.datetime) -> bool:
    return True
