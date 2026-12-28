"""The national register of road haulage companies: anyone may reuse it (docs/sources.md).

One record a company: the register repeats its licences on each of its establishments. Persons are left out, and the
name of the transport manager, before anything is written.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import zipfile

from ..feed import stamp
from ..raw import MAX_BYTES, FetchError
from .base import ask, instant_of, week

NAME = "haulage"
TOPIC = "transport/entreprises"
USAGE = "open"
SOURCE = "Ministère chargé des transports, registre des transporteurs"
FAMILY = "transport.company"
URL = ("https://www2.transports.developpement-durable.gouv.fr/registres/marchandises/"
       "SITR_Liste_des_entreprises_Marchandises_sortie_CSV.zip")
LIGHT = "dont Nombre_de_copies_LC_VUL_valides <= 3,5t"
KEPT = ("SIRET", "Raison_sociale", "Categorie_juridique", "Code_Postal", "Commune", "Siege_O_N",
        "Nombre_de_copies_LTI_valides", "Nombre_de_copies_LC_valides", LIGHT)
# The legal forms of a company or a body. One that is not known here is taken for a person's, and left out.
BODY = re.compile(r"(\(?autre\)? )?(sa|sarl|société|entreprise unipersonnelle|exploitation agricole à responsabilité|"
                  r"association|union|groupement|établissement public|personne morale)\b", re.I)


def is_body(form: str) -> bool:
    return bool(BODY.match(form.strip())) and "physique" not in form


def _clean(body: bytes) -> bytes:
    """The file of the archive with the columns kept and the companies alone. Its first column's title says its date."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            inside = next(i for i in z.infolist() if i.filename.lower().endswith(".csv"))
            if inside.file_size > MAX_BYTES:
                raise FetchError(f"more than {MAX_BYTES} bytes")
            rows = csv.DictReader(io.StringIO(z.read(inside).decode("utf-8-sig")))
    except (zipfile.BadZipFile, StopIteration):
        raise FetchError("not the archive expected") from None
    names = rows.fieldnames or [""]
    if missing := set(KEPT) - set(names):
        raise FetchError(f"columns missing: {', '.join(sorted(missing))}")
    out = io.StringIO()
    w = csv.DictWriter(out, [names[0], *KEPT], extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(r for r in rows if is_body(r["Categorie_juridique"]))
    return out.getvalue().encode()


def edition(web, now: dt.datetime) -> str:
    return week(now)


def collect(web, now: dt.datetime, last: str) -> list[dict]:
    body, known = ask(web, URL, 1.0, _clean)
    rows = csv.DictReader(io.StringIO(body.decode()))
    said = re.search(r"(\d\d)/(\d\d)/(\d{4})", (rows.fieldnames or [""])[0])
    if not said:
        raise FetchError("the file does not say its date")
    event = stamp(min(instant_of(f"{said[3]}-{said[2]}-{said[1]}T00:00:00Z"), known))
    found: dict[str, dict] = {}
    for r in rows:
        siren = r["SIRET"][:9]
        if not re.fullmatch(r"\d{14}", r["SIRET"]):
            continue
        ref = f"{NAME}:{siren}"
        mine = found.setdefault(ref, {
            "record_id": f"{ref}@{last}", "entity_id": ref, "source_family": FAMILY, "event_time": event,
            "available_time": stamp(known), "source": SOURCE, "usage": USAGE, "siren": siren,
            "name": r["Raison_sociale"], "postcode": "", "town": "", "national_copies": None,
            "community_copies": None, "community_copies_light": None})
        if r["Siege_O_N"] == "O" or not mine["town"]:
            mine.update(postcode=r["Code_Postal"], town=r["Commune"])
        for key, column in (("national_copies", KEPT[6]), ("community_copies", KEPT[7]),
                            ("community_copies_light", LIGHT)):
            if r[column].isdigit():  # a few hold a spreadsheet's error: unknown, never guessed
                mine[key] = max(mine[key] or 0, int(r[column]))
    return list(found.values())


def still(record: dict, now: dt.datetime) -> bool:
    return True
