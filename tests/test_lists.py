"""The whole lists, on invented answers: no test reaches the network."""

import datetime as dt
import io
import json
import zipfile

import pytest

from aqueduc import cli, lists, raw
from aqueduc.sources import ademe, companies, contracts, georisques, haulage, sitadel

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
DAY = dt.timedelta(days=1)
SITES = "etl/shared/{}/dechets/sites.json"
WORKS = "etl/shared/{}/dechets/chantiers.json"


def site(code=1, **over):
    return {"code_service": code, "libelle_service": f"Quarry {code}", "libelle_type_service": "Tri", "commune": "Town",
            "longitude": 2.5, "latitude": 48.5, "date_ouverture": "2001-02-03", "date_fermeture": "2999-12-31", **over}


def permit(number="P1", kind="NUM_DAU", **over):
    row = dict.fromkeys((*sitadel.COMMON, *sitadel.BUILDING, "NUM_PD", "ETAT_PD", "SURF_LOC_CREEE",
                         "NB_LGT_TOT_CREES"), "")
    return {**row, kind: number, "COMM": "99001", "DENOM_DEM": "BUILDER", "SIREN_DEM": "000000000", "ETAT_DAU": "2",
            "ETAT_PD": "2", "DATE_REELLE_AUTORISATION": "2026-06-01", "ADR_NUM_TER": "1", "ADR_LIBVOIE_TER": "MAIN ST",
            "SURF_LOC_CREEE": "2000", "NB_LGT_TOT_CREES": "50", **over}


class Web:
    """A publisher: two pages of sites, three lists of permits, their editions."""

    def __init__(self, sites=None, permits=None, changed="2026-12-04T10:00:00.123Z", month="2026-11",
                 published="2026-11-28T07:45:00.000Z", total=None):
        self.sites = [site(i) for i in range(10)] if sites is None else sites
        self.permits = [permit(f"P{i}") for i in range(10)] if permits is None else permits
        self.changed, self.month, self.published, self.total = changed, month, published, total
        self.down, self.urls = "", []

    def __call__(self, url):
        self.urls.append(url)
        if self.down and self.down in url:
            raise raw.FetchError("down")
        return self.say(url).encode()

    def say(self, url):
        if "/lines" in url:
            half = len(self.sites) // 2
            total = len(self.sites) if self.total is None else self.total
            if "after=" in url:
                return json.dumps({"results": self.sites[half:]})
            return json.dumps({"total": total, "results": self.sites[:half], "next": url + "&after=1"})
        if "ademe" in url:
            return json.dumps({"dataUpdatedAt": self.changed})
        if "/csv" not in url:
            return json.dumps({"millesime": self.month, "published": self.published})
        columns = url.split("columns=")[1].split(",")
        rows = [columns, *([p.get(c, "") for c in columns] for p in self.permits)]
        if "NUM_PD" in columns:
            rows = [columns, *([p["NUM_DAU"] if c == "NUM_PD" else p[c] for c in columns] for p in self.permits)]
        return "\ufeff" + "\n".join(";".join(r) for r in rows) + "\n"

    def downloads(self):
        return [u for u in self.urls if "/lines" in u or "/csv" in u]


def live(root, web, now=NOW):
    return raw.Live(root, now, get=web, clock=lambda: now, sleep=lambda s: None)


WASTE = (ademe, sitadel.DEMOLITION, sitadel.PREMISES, sitadel.HOUSING)


def go(root, web, now=NOW, sources=WASTE):
    web.urls.clear()
    topics = tuple(dict.fromkeys(s.TOPIC for s in sources))
    return lists.run(root, live(root, web, now), now, topics, sources)["lists"]


def rows(root, where, usage="open"):
    return {r["entity_id"]: r for r in json.loads((root / where.format(usage)).read_text(encoding="utf-8"))["records"]}


def test_the_lists_are_written_whole_in_the_open_feed(tmp_path):
    said = go(tmp_path, Web())
    assert {n: (x["rows"], x["new"]) for n, x in said.items()} == {
        "sinoe": (10, True), "sitadel-demolition": (10, True), "sitadel-premises": (10, True),
        "sitadel-housing": (10, True)}
    assert rows(tmp_path, SITES)["sinoe:3"] == {
        "record_id": "sinoe:3@2026-12-04T10:00:00Z", "entity_id": "sinoe:3", "source_family": "waste.site",
        "event_time": "2026-12-04T10:00:00Z", "available_time": "2026-12-05T06:00:00Z", "source": "ADEME, SINOE",
        "usage": "open", "name": "Quarry 3", "kind": "Tri", "operator": "", "phone": "", "address": "",
        "located_address": "", "town": "Town", "department": "", "lon": 2.5, "lat": 48.5, "position_score": None,
        "opened": "2001-02-03", "closed": None}
    works = rows(tmp_path, WORKS)
    assert len(works) == 30 and works["sitadel-demolition:P1"]["size"] is None
    assert works["sitadel-premises:P1"] == {
        "record_id": "sitadel-premises:P1@2026-11", "entity_id": "sitadel-premises:P1",
        "source_family": "waste.worksite", "event_time": "2026-06-01T00:00:00Z",
        "available_time": "2026-12-05T06:00:00Z", "source": "SDES, Sitadel", "usage": "open", "kind": "premises",
        "owner": "BUILDER", "siren": "000000000", "address": "1 MAIN ST", "postcode": "", "town": "",
        "commune": "99001", "granted": "2026-06-01", "begun": None, "size": 2000.0}
    assert rows(tmp_path, SITES, "personal") == rows(tmp_path, WORKS, "personal") == {}


def test_a_list_that_did_not_change_is_not_downloaded_again(tmp_path):
    web = Web()
    go(tmp_path, web)
    said = go(tmp_path, web, NOW + DAY)
    assert web.downloads() == [] and not any(x["new"] for x in said.values())
    assert len(rows(tmp_path, SITES)) == 10
    web.changed = "2026-12-06T10:00:00Z"
    assert go(tmp_path, web, NOW + 2 * DAY)["sinoe"]["new"] and len(web.downloads()) == 2


def test_another_version_reads_the_lists_again(tmp_path, monkeypatch):
    web = Web()
    go(tmp_path, web)
    monkeypatch.setattr(lists, "__version__", "9.9.9")
    assert all(x["new"] for x in go(tmp_path, web, NOW + DAY).values())


def test_an_edition_announced_but_not_published_is_not_asked_for(tmp_path):
    web = Web(month="2027-01", published="2026-12-30T07:45:00.000Z")
    assert go(tmp_path, web)["sitadel-housing"]["edition"] == "2026-12"
    assert all("millesime=2026-12" in u for u in web.downloads() if "/csv" in u)


@pytest.mark.parametrize("over", [
    {"SIREN_DEM": "", "DENOM_DEM": ""}, {"ETAT_DAU": "4"}, {"DATE_REELLE_DAACT": "2026-11-01"},
    {"SURF_LOC_CREEE": "999"}, {"DATE_REELLE_AUTORISATION": "2025-12-04"}, {"DATE_REELLE_AUTORISATION": "2027-06-01"},
    {"DATE_REELLE_AUTORISATION": "01/06/2026"}, {"SURF_LOC_CREEE": "large"}])
def test_a_permit_of_a_person_or_no_longer_of_use_is_left_out(tmp_path, over):
    web = Web(permits=[permit("P1"), permit("P2", **over)])
    go(tmp_path, web)
    assert [k for k in rows(tmp_path, WORKS) if "premises" in k] == ["sitadel-premises:P1"]


def test_two_works_of_one_number_are_both_kept_and_a_row_written_twice_is_one(tmp_path):
    first, second = permit("P1"), permit("P1", ADR_LIBVOIE_TER="OTHER ST", DATE_REELLE_AUTORISATION="2026-07-01")
    go(tmp_path, Web(permits=[second, first, first]))
    works = rows(tmp_path, WORKS)
    assert works["sitadel-housing:P1"]["address"] == "1 MAIN ST"
    assert works["sitadel-housing:P1-2"]["address"] == "1 OTHER ST"
    assert works["sitadel-housing:P1-2"]["record_id"] == "sitadel-housing:P1-2@2026-11"


def test_a_work_begun_counts_from_that_day_then_ages_out_without_a_new_edition(tmp_path):
    web = Web(permits=[permit("P1"), permit("P2", DATE_REELLE_AUTORISATION="2025-01-01", DATE_REELLE_DOC="2026-01-10")])
    go(tmp_path, web)
    assert "sitadel-housing:P2" in rows(tmp_path, WORKS)
    go(tmp_path, web, NOW + 60 * DAY)
    assert web.downloads() == [] and "sitadel-housing:P2" not in rows(tmp_path, WORKS)


@pytest.mark.parametrize("over", [{"lon": "x"}, {"lon": 200}, {"lon": 0, "lat": 0}, {"lon": None}])
def test_a_wrong_position_is_left_out_not_the_site(tmp_path, over):
    bad = site(1, longitude=over["lon"], latitude=over.get("lat", 48.5))
    go(tmp_path, Web(sites=[bad, site(2)]))
    assert rows(tmp_path, SITES)["sinoe:1"]["lon"] is None


def test_a_source_that_fails_keeps_its_rows_a_week_and_leaves_the_others(tmp_path):
    web = Web()
    go(tmp_path, web)
    web.down = "ademe"
    said = go(tmp_path, web, NOW + 7 * DAY)
    assert said["sinoe"]["fault"] == "down" and said["sinoe"]["rows"] == 10 and "fault" not in said["sitadel-housing"]
    assert go(tmp_path, web, NOW + 8 * DAY)["sinoe"]["rows"] == 0 and rows(tmp_path, SITES) == {}
    web.down = ""
    assert go(tmp_path, web, NOW + 9 * DAY)["sinoe"]["rows"] == 10


@pytest.mark.parametrize("broken", [
    {"sites": [site(i) for i in range(6)]}, {"sites": []}, {"total": 99}, {"sites": [{"no": "code"}] * 10}])
def test_a_broken_answer_never_replaces_the_list(tmp_path, broken):
    go(tmp_path, Web())
    said = go(tmp_path, Web(changed="2026-12-05T01:00:00Z", **broken), NOW + DAY)["sinoe"]
    assert said["fault"] and len(rows(tmp_path, SITES)) == 10
    assert go(tmp_path, Web(changed="2026-12-05T01:00:00Z"), NOW + 2 * DAY)["sinoe"]["new"]


def test_a_missing_column_or_a_next_page_elsewhere_is_refused(tmp_path):
    web = Web()
    said = web.say
    web.say = lambda url: said(url).replace("SURF_LOC_CREEE", "X").replace("https://data.ademe.fr", "https://example.org")
    got = go(tmp_path, web)
    assert "columns missing: SURF_LOC_CREEE" == got["sitadel-premises"]["fault"]
    assert "own address" in got["sinoe"]["fault"]


def test_a_state_that_cannot_be_read_only_costs_a_download(tmp_path):
    web = Web()
    go(tmp_path, web)
    for broken in ("{", '{"v": 1, "lists": {"sinoe": 3}}'):
        (tmp_path / "etl" / "lists.json").write_text(broken, encoding="utf-8")
        assert go(tmp_path, web, NOW + DAY)["sinoe"]["new"]


def test_the_command_takes_topics_and_a_run_is_read_again(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    web = Web()
    monkeypatch.setattr(cli, "Live", lambda root, now: live(root, web, NOW))
    assert cli.main(["lists", "marche/cours"]) == 2
    assert cli.main(["lists", "dechets/sites"]) == 0 and not [u for u in web.urls if "/csv" in u]
    monkeypatch.setattr(raw, "http_get", lambda url: pytest.fail("the network"))
    capsys.readouterr()
    assert cli.main(["replay", "20261205T060000Z"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["faults"] == {} and {r["entity_id"]: r for r in said["records"]["sinoe"]} == rows(tmp_path, SITES)
    next((tmp_path / "etl" / "raw" / "20261205T060000Z").glob("0001.bin")).write_bytes(b"changed")
    assert cli.main(["replay", "20261205T060000Z"]) == 0 and "not the answer" in capsys.readouterr().out
    web.down = "ademe"
    assert cli.main(["lists", "dechets/sites"]) == 1


# ---- the lists that name persons: these are left out before anything is written

SOMEONE = "Jane Doe"


def haul(siret, form="Société par actions simplifiée (SAS)", seat="O", town="Town", copies="3", light="1", **over):
    return {"SIRET": siret, "Raison_sociale": "HAULIER", "Categorie_juridique": form, "Code_Postal": "99000",
            "Commune": town, "Siege_O_N": seat, "Gestionnaire_de_transport": SOMEONE,
            "Nombre_de_copies_LTI_valides": "0", "Nombre_de_copies_LC_valides": copies, haulage.LIGHT: light, **over}


def register(*companies_, title="Situation au : 04/12/2026", drop="", name="list.csv"):
    columns = [title, *(k for k in haul("") if k != drop)]
    text = "\n".join(",".join(f'"{r.get(c, "")}"' for c in columns) for r in [dict(zip(columns, columns, strict=True)),
                                                                            *companies_])
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, "\ufeff" + text)
    return out.getvalue()


def company(siren, **over):
    seat = {"siret": f"{siren}00011", "adresse": "1 MAIN ST 99000 TOWN", "code_postal": "99000", "commune": "99001",
            "libelle_commune": "TOWN", "longitude": "2.5", "latitude": "48.5", "statut_diffusion_etablissement": "O"}
    return {"siren": siren, "nom_raison_sociale": "RECYCLER", "nature_juridique": "5710",
            "activite_principale": "38.11Z", "date_creation": "2001-02-03", "nombre_etablissements_ouverts": 2,
            "opposition_diffusion_commerciale": True,
            "statut_diffusion": "O", "dirigeants": [{"nom": SOMEONE}], **over,
            "siege": {**seat, **over.get("siege", {})}}


def installation(code, name="SARL SCRAP", **over):
    return {"codeAIOT": code, "raisonSociale": name, "siret": "00000000000011", "adresse1": "1 MAIN ST",
            "codePostal": "99000", "codeInsee": "99001", "commune": "TOWN", "longitude": 2.5, "latitude": 48.5,
            "regime": "Autorisation", "etatActivite": "En exploitation avec titre", "statutSeveso": "Non Seveso",
            "ied": False, "date_maj": "2026-10-14/11-18-02", "inspections": [{"by": SOMEONE}],
            "rubriques": [{"numeroRubrique": "2760", "alinea": "2", "regimeAutoriseAlinea": "Autorisation",
                           "quantiteTotale": "500.000", "unite": "t", "nature": "x"},
                          {"numeroRubrique": "2718", "alinea": None, "regimeAutoriseAlinea": "Déclaration",
                           "quantiteTotale": "0.000", "unite": "t"},
                          {"numeroRubrique": "4801", "quantiteTotale": "9", "unite": "t"}], **over}


class Answers:
    """What each address says, in turn; the last answer is said again."""

    def __init__(self, *said):
        self.said, self.urls = list(said), []

    def __call__(self, url):
        self.urls.append(url)
        said = self.said.pop(0) if len(self.said) > 1 else self.said[0]
        if isinstance(said, Exception):
            raise said
        return said if isinstance(said, bytes) else json.dumps(said).encode()


def search(*results, total=None, pages=1):
    return {"total_results": len(results) if total is None else total, "total_pages": pages, "results": results}


def sites(*data, total=None, pages=1):
    return {"results": len(data) if total is None else total, "total_pages": pages, "data": data}


def written(root):
    return b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file()).decode()


HAUL, FIRMS, ICPE = (f"etl/shared/{{}}/{t}.json" for t in (haulage.TOPIC, companies.TOPIC, georisques.TOPIC))


def test_the_register_gives_one_record_a_company_and_no_person(tmp_path):
    said = go(tmp_path, Answers(register(
        haul("11111111100022", seat="N", town="Elsewhere"), haul("11111111100011", copies="7"),
        haul("22222222200011", "Artisan", Raison_sociale=SOMEONE), haul("33333333300011", "", Raison_sociale=SOMEONE),
        haul("44444444400011", "Société créée de fait entre personnes physiques", Raison_sociale=SOMEONE),
        haul("55555555500011", Nombre_de_copies_LTI_valides="#ERROR"), haul("bad"))), sources=(haulage,))
    assert said["haulage"] == {"edition": "2026-W49", "rows": 2, "new": True}
    assert rows(tmp_path, HAUL)["haulage:111111111"] == {
        "record_id": "haulage:111111111@2026-W49", "entity_id": "haulage:111111111", "source_family": haulage.FAMILY,
        "event_time": "2026-12-04T00:00:00Z", "available_time": "2026-12-05T06:00:00Z", "source": haulage.SOURCE,
        "usage": "open", "siren": "111111111", "name": "HAULIER", "postcode": "99000", "town": "Town",
        "national_copies": 0, "community_copies": 7, "community_copies_light": 1}
    assert rows(tmp_path, HAUL)["haulage:555555555"]["national_copies"] is None
    assert SOMEONE not in written(tmp_path) and '"cleaned": true' in written(tmp_path)


@pytest.mark.parametrize(("answer", "why"), [
    (b"not a zip", "not the archive"), (register(haul("1"), name="list.txt"), "not the archive"),
    (register(drop="Commune"), "columns missing: Commune"),
    (register(haul("11111111100011"), title="List"), "does not say its date")])
def test_a_register_of_another_shape_is_refused(tmp_path, answer, why):
    assert why in go(tmp_path, Answers(answer), sources=(haulage,))["haulage"]["fault"]


def test_a_list_without_an_edition_is_read_once_a_week(tmp_path):
    web = Answers(register(haul("11111111100011")))
    go(tmp_path, web, sources=(haulage,))
    go(tmp_path, web, NOW + DAY, sources=(haulage,))
    assert web.urls == []
    assert go(tmp_path, web, NOW + 2 * DAY, sources=(haulage,))["haulage"]["new"]  # Monday


def test_the_companies_come_without_persons_nor_those_who_refused(tmp_path):
    web = Answers(
        search(company("111111111"), company("222222222", siege={"adresse": f"CHEZ {SOMEONE} 1 MAIN ST"}), total=6,
               pages=2),
        search(company("333333333", nature_juridique="1000", nom_raison_sociale=SOMEONE),
               company("444444444", statut_diffusion="P", nom_raison_sociale=SOMEONE),
               company("555555555", siege={"statut_diffusion_etablissement": "P"}, nom_raison_sociale=SOMEONE),
               company("666666666", nom_raison_sociale=None, nom_complet=SOMEONE), total=6, pages=2),
        search(company("111111111")), search())
    go(tmp_path, web, sources=(companies,))
    assert len(web.urls) == 5 and all("minimal=true" in u for u in web.urls)
    got = rows(tmp_path, FIRMS)
    assert set(got) == {"company:111111111", "company:222222222"}
    first = got["company:111111111"]
    assert (first["kind"], first["no_prospecting"], first["lon"], first["town"]) == ("collection", True, 2.5, "TOWN")
    assert got["company:222222222"]["address"] == "1 MAIN ST"
    assert SOMEONE not in written(tmp_path)


@pytest.mark.parametrize(("answer", "why"), [
    (search(company("111111111"), total=50), "1 rows read, 50 announced"),
    (search(company("111111111"), pages=401), "more companies than the search gives")])
def test_a_search_that_does_not_give_every_company_is_refused(tmp_path, answer, why):
    assert why in go(tmp_path, Answers(answer), sources=(companies,))["company"]["fault"]


def test_a_page_that_fails_is_asked_again_unless_told_to_stop(tmp_path):
    web = Answers(raw.FetchError("cut"), raw.FetchError("cut"), sites(installation("1")))
    assert go(tmp_path, web, sources=(georisques,))["icpe"]["new"] and len(web.urls) == 3
    for error, asked in ((raw.FetchError("cut"), 3), (raw.FetchError("slow down", stop=True), 1)):
        web = Answers(error)
        assert go(tmp_path, web, NOW + 7 * DAY, sources=(georisques,))["icpe"]["fault"] and len(web.urls) == asked


def test_an_installation_keeps_its_volumes_and_its_name_only_when_it_is_a_body_s(tmp_path):
    names = {"1": "SARL SCRAP", "2": SOMEONE, "3": f"Monsieur {SOMEONE} SARL", "4": "CC DU LAC",
             "5": "Déchèterie du lac", "6": f"{SOMEONE} RECYCLAGE", "7": None}
    web = Answers(sites(*(installation(c, n) for c, n in names.items()), total=8, pages=2),
                  sites(installation("8", date_maj=None), total=8, pages=2))
    go(tmp_path, web, sources=(georisques,))
    got = rows(tmp_path, ICPE)
    assert len(web.urls) == 2 and {k[5:] for k, r in got.items() if r["name"]} == {"1", "4", "5", "8"}
    assert all((r["name"] is None) == (r["siret"] is None) == (r["address"] is None) for r in got.values())
    assert got["icpe:2"]["headings"] == [
        {"code": "2760", "line": "2", "regime": "Autorisation", "amount": 500.0, "unit": "t"},
        {"code": "2718", "line": None, "regime": "Déclaration", "amount": None, "unit": None}]
    assert got["icpe:2"]["event_time"] == "2026-10-14T00:00:00Z"
    assert SOMEONE not in written(tmp_path)


def test_a_cleaned_run_is_read_again_as_it_was_kept(tmp_path):
    go(tmp_path, Answers(register(haul("11111111100011"))), sources=(haulage,))
    again = lists.replay(raw.Replay(tmp_path, "20261205T060000Z"), NOW, ["haulage"])
    assert again["faults"] == {}
    assert {r["entity_id"]: r for r in again["records"]["haulage"]} == rows(tmp_path, HAUL)


def award(number="A1", winner="11111111100011", **over):
    row = dict.fromkeys(contracts.COLUMNS)
    return {**row, "id": number, "acheteur_id": "20000000000011", "codecpv": "45111100-9", "objet": "Demolition",
            "montant": 1000.0, "datenotification": "2026-11-01", "dureemois": 6, "lieuexecution_code": "99000",
            "lieuexecution_typecode": "Code postal", "titulaire_id_1": winner, "titulaire_typeidentifiant_1": "SIRET",
            "titulaire_id_2": "CDL", "titulaire_typeidentifiant_2": "CDL", **over}


class Awards:
    """The list of contracts, and who the winners are."""

    def __init__(self, *awards, firms=(), modified="2026-12-04T10:00:00.5+00:00"):
        self.awards, self.firms, self.modified = awards, {f["siren"]: f for f in firms}, modified
        self.down, self.urls = {}, []

    def __call__(self, url):
        self.urls.append(url)
        siren = url.split("q=")[1][:9] if "/search?" in url else ""
        if siren in self.down:
            raise self.down[siren]
        if siren:
            return json.dumps(search(*([self.firms[siren]] if siren in self.firms else []))).encode()
        return json.dumps(list(self.awards) if "/exports/" in url else
                          {"metas": {"default": {"modified": self.modified}}}).encode()

    def looked_up(self):
        return [u.split("q=")[1][:9] for u in self.urls if "/search?" in u]


AWARDS = f"etl/shared/{{}}/{contracts.TOPIC}.json"


def test_a_contract_names_its_winner_when_it_is_a_company(tmp_path):
    web = Awards(award(), award("A2", "22222222200011"), award("A3", "33333333300011"), award("A4", "44444444400011"),
                 award("A5", "TVA123"),
                 award("A6", titulaire_id_2="55555555500011", titulaire_typeidentifiant_2="SIRET"),
                 firms=[company("111111111"), company("222222222", nature_juridique="1000", nom_raison_sociale=SOMEONE),
                        company("333333333", statut_diffusion="P", nom_raison_sociale=SOMEONE), company("555555555")])
    assert go(tmp_path, web, sources=(contracts,))["contract"] == {
        "edition": "2026-12-04T10:00:00Z", "rows": 3, "new": True}
    got = rows(tmp_path, AWARDS)
    buyer = "contract:20000000000011"
    assert set(got) == {f"{buyer}-A1-111111111", f"{buyer}-A6-111111111", f"{buyer}-A6-555555555"}
    assert got[f"{buyer}-A1-111111111"] == {
        "record_id": f"{buyer}-A1-111111111@2026-12-04T10:00:00Z", "entity_id": f"{buyer}-A1-111111111",
        "source_family": "waste.contract", "event_time": "2026-11-01T00:00:00Z",
        "available_time": "2026-12-05T06:00:00Z", "source": contracts.SOURCE, "usage": "open", "kind": "demolition",
        "title": "Demolition", "siren": "111111111", "buyer": "20000000000011", "notified": "2026-11-01", "months": 6,
        "amount": 1000.0, "postcode": "99000", "commune": None, "department": None, "name": "RECYCLER",
        "no_prospecting": True, "company_read": "2026-12-05T06:00:00Z"}
    assert SOMEONE not in written(tmp_path)


@pytest.mark.parametrize(("code", "words", "kind"), [
    ("45111100-9", "Works", "demolition"), ("45223220-4", "Works", "shell"), ("45262522-6", "Lot 1", "shell"),
    ("45000000-7", "Lot 2 : gros-œuvre", "shell"), ("45210000-2", "Déconstruction d'une halle", "demolition"),
    ("45110000-1", "DEMOLITION GROS OEUVRE", "shell"), ("45000000-7", "Démolition d'une école, lot 4 : peinture", None),
    ("45223220-4", "Gros œuvre et second œuvre, lot 10 : ascenseurs", None),
    ("45223220-4", "School L8 -MENUISERIES BOIS", None), ("45000000-7", "Bridge, GROS-OEUVRE L1", "shell"),
    ("45262660-5", "Démolition", None),
    ("45000000-7", "Works", None), ("45310000-3", "Démolition", None), (None, None, None)])
def test_the_trade_is_read_in_the_code_then_in_the_words_of_the_lot(tmp_path, code, words, kind):
    web = Awards(award(), award("A2", codecpv=code, objet=words), firms=[company("111111111")])
    go(tmp_path, web, sources=(contracts,))
    assert rows(tmp_path, AWARDS).get("contract:20000000000011-A2-111111111", {}).get("kind") == kind


def test_a_contract_too_old_over_or_misdated_is_left_out_and_ages_out(tmp_path):
    web = Awards(award(), award("A2", datenotification="2026-06-01"), award("A3", dureemois=1),
                 award("A4", dureemois=0), award("A5", datenotification="2027-01-01"),
                 award("A6", datenotification="soon"),
                 firms=[company("111111111")])
    go(tmp_path, web, sources=(contracts,))
    assert {k.split("-")[1] for k in rows(tmp_path, AWARDS)} == {"A1", "A4"}
    go(tmp_path, web, NOW + 160 * DAY, sources=(contracts,))
    assert rows(tmp_path, AWARDS) == {}


def test_a_contract_written_twice_is_one_and_two_of_one_number_are_told_apart(tmp_path):
    web = Awards(award(), award(montant=2000.0), award(objet="Demolition, lot 2"), firms=[company("111111111")])
    go(tmp_path, web, sources=(contracts,))
    got = {k.removeprefix("contract:20000000000011-A1-"): r for k, r in rows(tmp_path, AWARDS).items()}
    assert {k: (r["title"], r["amount"]) for k, r in got.items()} == {
        "111111111": ("Demolition", None), "111111111-2": ("Demolition, lot 2", 1000.0)}


@pytest.mark.parametrize(("kind", "code", "place"), [
    ("Code postal", "99000", ("99000", None, None)), ("Code commune", "2A001", (None, "2A001", None)),
    ("Code département", "99", (None, None, "99")), ("Code postal", "9900", (None, None, None)),
    ("Code pays", "FR", (None, None, None)), (None, None, (None, None, None))])
def test_the_place_is_kept_as_precisely_as_it_is_written(tmp_path, kind, code, place):
    go(tmp_path, Awards(award(lieuexecution_typecode=kind, lieuexecution_code=code), firms=[company("111111111")]),
       sources=(contracts,))
    r, = rows(tmp_path, AWARDS).values()
    assert (r["postcode"], r["commune"], r["department"]) == place


def test_words_that_name_a_person_are_not_kept(tmp_path):
    web = Awards(award(objet=f"Démolition chez Mme {SOMEONE}"), firms=[company("111111111")])
    go(tmp_path, web, sources=(contracts,))
    assert [r["title"] for r in rows(tmp_path, AWARDS).values()] == [None] and SOMEONE not in written(tmp_path)


def test_a_winner_is_asked_for_once_a_month_and_the_run_is_read_again(tmp_path):
    web = Awards(award(), award("A2", "22222222200011"), firms=[company("111111111"), company("222222222")])
    go(tmp_path, web, sources=(contracts,))
    assert web.looked_up() == ["111111111", "222222222"]
    web.awards, web.modified = (*web.awards, award("A3", "33333333300011")), "2026-12-05T10:00:00Z"
    web.firms["333333333"] = company("333333333")
    go(tmp_path, web, NOW + DAY, sources=(contracts,))
    assert web.looked_up() == ["333333333"] and len(rows(tmp_path, AWARDS)) == 3
    again = lists.replay(raw.Replay(tmp_path, "20261206T060000Z"), NOW + DAY, ["contract"])
    assert again["faults"] == {}
    assert {r["entity_id"]: r for r in again["records"]["contract"]} == rows(tmp_path, AWARDS)
    web.modified = "2027-01-04T10:00:00Z"
    go(tmp_path, web, NOW + 30 * DAY, sources=(contracts,))
    assert web.looked_up() == ["111111111", "222222222"]


@pytest.mark.parametrize("error", [raw.FetchError("down"), raw.FetchError("slow down", stop=True)])
def test_a_search_that_does_not_answer_refuses_the_list(tmp_path, error):
    web = Awards(award(), award("A2", "22222222200011"), firms=[company("111111111")])
    web.down["222222222"] = error
    assert go(tmp_path, web, sources=(contracts,))["contract"]["fault"]


def test_an_installation_takes_the_name_of_a_known_company_or_public_body(tmp_path):
    go(tmp_path, Answers(search(company("333333333")), search()), sources=(companies,))
    go(tmp_path, Answers(register(haul("44444444400011"))), sources=(haulage,))
    numbers = {"1": "20000000000011", "2": "33333333300022", "3": "44444444400022", "4": "55555555500011",
               "5": None}
    go(tmp_path, Answers(sites(*(installation(c, f"{SOMEONE} yard", siret=s) for c, s in numbers.items()),
                               installation("6", f"Madame {SOMEONE}", siret="10000000000011"))), sources=(georisques,))
    got = {k[5:]: (r["name"], r["siret"]) for k, r in rows(tmp_path, ICPE).items()}
    assert got == {"1": (f"{SOMEONE} yard", numbers["1"]), "2": ("RECYCLER", numbers["2"]),
                   "3": ("HAULIER", numbers["3"]), "4": (None, None), "5": (None, None), "6": (None, None)}
