"""The public works contracts awarded in France, demolition and shell works: anyone may reuse them (docs/sources.md).

The State's list of awarded contracts gives a winner by its SIRET number alone. Who it is comes from the company
search: a sole trader, or a company that refused to be given out, is left out of the feed. What is known of a winner is
kept for a month, so that a day's run asks only for the new ones.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import quote

from ..feed import instant, stamp
from ..raw import FetchError
from .base import ask, enough, instant_of

NAME = "contract"
TOPIC = "dechets/marches"
USAGE = "open"
SOURCE = "Ministère de l'Économie, données essentielles de la commande publique"
FAMILY = "waste.contract"
RECALLS = (TOPIC,)

API = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/decp-2022-marches-valides"
COMPANY = "https://recherche-entreprises.api.gouv.fr/search?q={siren}&minimal=true&include=siege&per_page=1"
RECENT = dt.timedelta(days=183)
FRESH = dt.timedelta(days=30)
WINNERS = tuple((f"titulaire_id_{i}", f"titulaire_typeidentifiant_{i}") for i in (1, 2, 3))
COLUMNS = ("id", "acheteur_id", "codecpv", "objet", "montant", "datenotification", "dureemois", "lieuexecution_code",
           "lieuexecution_typecode", *(c for pair in WINNERS for c in pair))

# The European codes for works that say the trade, and those that leave it to the words of the contract.
DEMOLITION, SHELL = ("451111", "451113"), ("45223220", "45262311", "4526252", "4526251", "45262500")
GENERAL = ("4500", "4510", "4511", "4520", "4521", "4522", "4526", "4545")
ASBESTOS = "45262660"
DEMOLISH = re.compile(r"d[ée]moli|d[ée]constru", re.I)
BUILD = re.compile(r"gros[ -]*(œ|oe)uvre|ma[çc]onner", re.I)
OTHER = re.compile(r"[ée]lectri|plomberie|chauff|peintur|ascens|[ée]l[ée]vat|menuis|couvert|charpent|carrel|cloison|"
                   r"pl[âa]tr|serrur|m[ée]tall|[ée]tanch|fa[çc]ade|sols|r[ée]seaux|espaces? verts?", re.I)
PERSON = re.compile(r"\b(Monsieur|Madame|Mademoiselle|Mme|Mlle|Mr|M\.)\s*[A-ZÉÈ]|@|\b0\d([ .]?\d\d){4}\b")


def _kind(code: str, words: str) -> str | None:
    """Demolition, shell, or neither. A contract in lots names its own last: « Building a school, lot 2: roof »."""
    lots = [m for m in re.finditer(r"\blots?\b|\bL ?\d+\b", words, re.I) if re.search(r"[^\W\d]{3}", words[m.end():])]
    own = words[lots[-1].start():] if lots else words
    demolish, build = bool(DEMOLISH.search(own)), bool(BUILD.search(own))
    if code.startswith((*DEMOLITION, *SHELL)):
        if lots and OTHER.search(own) and not demolish and not build:
            return None
        return "demolition" if code.startswith(DEMOLITION) else "shell"
    if code == ASBESTOS or not code.startswith(GENERAL):
        return None
    return "shell" if build else "demolition" if demolish else None


def _winners(r: dict) -> list[str]:
    found = (str(r[number])[:9] for number, kind in WINNERS
             if r[kind] == "SIRET" and re.fullmatch(r"\d{14}", str(r[number])))
    return list(dict.fromkeys(found))


def _known(rows: list[dict], now: dt.datetime) -> dict[str, dict]:
    """The winners of the feed in place that were asked for less than a month ago."""
    return {r["siren"]: {"name": r["name"], "no_prospecting": r["no_prospecting"], "read": r["company_read"]}
            for r in rows if now - instant(r["company_read"]) < FRESH}


def _company(body: bytes) -> bytes:
    """The name of a company, not of a person (legal form 1) nor of one that refused to be given out."""
    kept = [{k: r[k] for k in ("siren", "nom_raison_sociale", "opposition_diffusion_commerciale")}
            for r in json.loads(body)["results"] if r["statut_diffusion"] == "O" and r["nom_raison_sociale"]
            and not str(r["nature_juridique"] or "1").startswith("1")]
    return json.dumps({"results": kept}, ensure_ascii=False).encode()


def edition(web, now: dt.datetime) -> str:
    about = json.loads(web.get(API)[0])
    return stamp(instant_of(about["metas"]["default"]["modified"]))


def collect(web, now: dt.datetime, last: str, recalled: dict[str, list[dict]]) -> list[dict]:
    def clean(body: bytes) -> bytes:
        kept = []
        for r in json.loads(body):
            words = " ".join((r["objet"] or "").split())
            if kind := _kind((r["codecpv"] or "")[:8], words):
                kept.append({**{c: r[c] for c in COLUMNS}, "kind": kind,
                             "objet": None if PERSON.search(words) else words})
        return json.dumps({"contracts": kept, "companies": _known(recalled.get(TOPIC, []), now)},
                          ensure_ascii=False).encode()

    codes = " or ".join(f"startswith(codecpv,'{c}')" for c in GENERAL)
    where = f"({codes}) and datenotification>=date'{(now - RECENT).date()}'"
    body, known = web.get(f"{API}/exports/json?select={','.join(COLUMNS)}&where={quote(where)}", clean=clean)
    page = json.loads(body)
    found: dict[tuple, dict] = {}
    for r in page["contracts"]:
        for siren in _winners(r):
            record = _record(r, siren, last, known)
            if not record or not still(record, now):
                continue
            first = found.setdefault((record["entity_id"], record["title"]), record)
            if first["amount"] != record["amount"]:  # one contract written with several amounts: none is sure
                first["amount"] = None
    named = _names(web, sorted({r["siren"] for r in found.values()}), page["companies"])
    return _told_apart([{**r, **named[r["siren"]]} for r in found.values() if r["siren"] in named])


def _names(web, wanted: list[str], companies: dict[str, dict]) -> dict[str, dict]:
    named, asked, silent = {}, 0, 0
    for siren in wanted:
        if company := companies.get(siren):
            named[siren] = {**company, "company_read": company["read"]}
            del named[siren]["read"]
            continue
        asked += 1
        try:
            body, at = ask(web, COMPANY.format(siren=siren), 0.2, _company)
        except FetchError as e:
            if e.stop:
                raise
            silent += 1
            continue
        for r in json.loads(body)["results"]:
            if r["siren"] == siren:
                named[siren] = {"name": r["nom_raison_sociale"], "company_read": stamp(at),
                                "no_prospecting": r["opposition_diffusion_commerciale"]}
    enough(asked - silent, asked)
    return named


def _record(r: dict, siren: str, last: str, known: dt.datetime) -> dict | None:
    try:
        event = instant_of(f"{r['datenotification']}T00:00:00Z")
    except ValueError:
        return None
    if event > known:  # a date typed wrong
        return None
    ref = f"{NAME}:{r['acheteur_id']}-{r['id']}-{siren}"
    code, place = str(r["lieuexecution_code"] or ""), r["lieuexecution_typecode"]
    return {"record_id": f"{ref}@{last}", "entity_id": ref, "source_family": FAMILY, "event_time": stamp(event),
            "available_time": stamp(known), "source": SOURCE, "usage": USAGE, "kind": r["kind"], "title": r["objet"],
            "siren": siren, "buyer": r["acheteur_id"], "notified": r["datenotification"],
            "months": r["dureemois"] or None, "amount": r["montant"] or None,
            "postcode": code if place == "Code postal" and re.fullmatch(r"\d{5}", code) else None,
            "commune": code if place == "Code commune" and re.fullmatch(r"\d[\dAB]\d{3}", code) else None,
            "department": code if place == "Code département" else None}


def _told_apart(records: list[dict]) -> list[dict]:
    """Two contracts of a buyer may bear one number: the first keeps it, by title, the next are ``-2``, ``-3``..."""
    seen: dict[str, int] = {}
    for r in sorted(records, key=lambda r: (r["entity_id"], r["title"] or "")):
        ref = r["entity_id"]
        seen[ref] = seen.get(ref, 0) + 1
        if seen[ref] > 1:
            r["entity_id"] = f"{ref}-{seen[ref]}"
            r["record_id"] = f"{r['entity_id']}@{r['record_id'].rsplit('@', 1)[1]}"
    return records


def still(record: dict, now: dt.datetime) -> bool:
    """Awarded for less than six months, and not over."""
    since = now - instant(record["event_time"])
    return since.days <= RECENT.days and (not record["months"] or since.days <= record["months"] * 30.5)
