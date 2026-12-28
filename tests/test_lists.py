"""The whole lists, on invented answers: no test reaches the network."""

import datetime as dt
import json

import pytest

from aqueduc import cli, lists, raw
from aqueduc.sources import sitadel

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


def go(root, web, now=NOW, **over):
    web.urls.clear()
    return lists.run(root, live(root, web, now), now, **over)["lists"]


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
