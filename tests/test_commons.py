"""The credits of Commons's files, on invented answers: no test reaches the network."""

import datetime as dt
import json
import urllib.parse

import pytest

from aqueduc import cli, commons, feed, fiche, raw

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
WEEK = dt.timedelta(days=7)
HERON = "Pond Heron Mk II (Post Facelift)"
FICHE = 'fiche = 1\nname = "pond"\nusage = "company"\nphotos = ["' + HERON + '"]\n'


DEED = "https://creativecommons.org/licenses/by-sa/4.0"


def photo(name, licence="CC BY-SA 4.0", author='<a href="//x">A. Wren</a>', mime="image/jpeg", deed=DEED,
          media="BITMAP", **more):
    meta = {"LicenseShortName": licence, "Artist": author, "ImageDescription": "A  <b>heron</b> &amp; its\n nest",
            "LicenseUrl": deed}
    return {"title": f"File:{name}.jpg", "imageinfo": [{
        "timestamp": "2020-05-01T10:00:00Z", "url": f"https://up.example/{name}.jpg", "width": 4000,
        "size": 9000, "height": 3000,
        "descriptionurl": f"https://commons.example/File:{name}.jpg", "mime": mime, "mediatype": media,
        "sha1": f"5a{name}",
        "thumburl": f"https://up.example/1280px-{name}.jpg",
        "extmetadata": {k: {"value": v} for k, v in meta.items() if v is not None}, **more}]}


class Web:
    """Commons, by pages of what it is given; every address asked is kept."""

    def __init__(self, *pages):
        self.pages, self.asked = pages, []

    def __call__(self, url, **_):
        self.asked.append(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query))
        page = self.pages[int(self.asked[-1].get("gcmcontinue", ["0"])[0])]
        if isinstance(page, Exception):
            raise page
        return json.dumps(page).encode()


def answer(*found, then=None):
    more = {"continue": {"gcmcontinue": str(then), "continue": "-"}} if then else {}
    return {"query": {"pages": list(found)}, **more}


def live(root, web, now=NOW):
    return raw.Live(root, now, web, lambda: now, lambda _: None)


def run(root, web, now=NOW, categories=(HERON,)):
    return commons.run(root, live(root, web, now), now, categories)


def held(root, usage="open"):
    return json.loads((root / f"etl/shared/{usage}/photos/commons.json").read_text(encoding="utf-8"))["records"]


def test_a_photo_comes_with_its_author_its_licence_and_its_addresses(tmp_path):
    web = Web(answer(photo("a"), then=1), answer(photo("b", "CC BY 2.0")))
    said = run(tmp_path, web)
    assert said["categories"][HERON] == {"edition": "2026-W49", "rows": 2, "new": True} and not commons.failed(said)
    a, b = held(tmp_path)
    assert (a["title"], a["author"], a["licence"]) == ("a.jpg", "A. Wren", "CC BY-SA 4.0")
    assert (a["description"], a["taken"], a["width"]) == ("A heron & its nest", None, 4000)
    assert a["url"] == "https://commons.example/File:a.jpg" and a["small"].endswith("1280px-a.jpg")
    assert (a["usage"], a["category"], b["licence"]) == ("open", HERON, "CC BY 2.0")
    assert held(tmp_path, "personal") == []
    assert web.asked[0]["gcmtitle"] == [f"Category:{HERON}"] and len(web.asked) == 2


@pytest.mark.parametrize("left", [
    photo("x", "GFDL"), photo("x", "CC BY-NC 2.0"), photo("x", "Copyrighted free use"), photo("x", None),
    photo("x", author=None), photo("x", author="<i></i>"), photo("x", mime="video/webm"), {"title": "File:x.jpg"}])
def test_what_is_not_surely_free_or_names_nobody_is_left_out(tmp_path, left):
    run(tmp_path, Web(answer(photo("a"), left)))
    assert [r["title"] for r in held(tmp_path)] == ["a.jpg"]


@pytest.mark.parametrize("licence", ["CC0", "Public domain", "CC BY-SA 3.0 de", "CC BY 4.0"])
def test_the_free_licences(tmp_path, licence):
    run(tmp_path, Web(answer(photo("a", licence))))
    assert held(tmp_path)[0]["licence"] == licence


@pytest.mark.parametrize(("deed", "kept"), [
    (DEED, DEED), ("http://www.creativecommons.org/licenses/by-sa/4.0", DEED), (None, None),
    ("javascript:alert(1)//creativecommons.org/licenses/by-sa/4.0", None),
    ("https://evil.example/licenses/by/4.0", None),
    ("https://creativecommons.org.evil.example/licenses/by/4.0", None), (DEED + '" onclick="x', None)])
def test_only_the_licences_own_page_is_kept(tmp_path, deed, kept):
    run(tmp_path, Web(answer(photo("a", deed=deed))))
    assert held(tmp_path)[0]["licence_url"] == kept


def test_a_category_is_read_once_a_week_and_a_refusal_leaves_what_was_there(tmp_path):
    run(tmp_path, Web(answer(photo("a"))))
    same = Web()
    assert run(tmp_path, same, NOW + dt.timedelta(hours=1))["categories"][HERON]["new"] is False and not same.asked
    said = run(tmp_path, Web(raw.FetchError("commons.wikimedia.org: HTTP 429", stop=True)), NOW + WEEK)
    assert commons.failed(said) and said["categories"][HERON]["rows"] == 1 and len(held(tmp_path)) == 1
    said = run(tmp_path, Web({"error": {"code": "maxlag"}}), NOW + WEEK)
    assert said["categories"][HERON]["fault"] == "commons.wikimedia.org: maxlag"


def test_an_empty_or_unknown_category_is_a_fault(tmp_path):
    said = run(tmp_path, Web({"batchcomplete": True}))
    assert "0 rows" in said["categories"][HERON]["fault"] and held(tmp_path) == []


def test_a_long_category_stops_at_the_most(tmp_path):
    web = Web(answer(photo("a"), then=1), answer(photo("b"), then=1))
    run(tmp_path, web)
    assert len(web.asked) == commons.MAX_FILES // commons.PAGE and len(held(tmp_path)) == 2


@pytest.mark.parametrize("name", ["", " Heron", "Category:Heron", "Heron|Wren", "Pond_Heron", "x" * 201, "a\nb"])
def test_a_wrong_category_is_said_in_the_fiche(name):
    with pytest.raises(feed.SetupError, match="photos: .* is not a category"):
        fiche.parse(f'fiche = 1\nname = "pond"\nusage = "company"\nphotos = [{json.dumps(name)}]\n')


def test_too_many_categories_are_refused():
    many = json.dumps([f"Heron {i}" for i in range(commons.MAX_CATEGORIES + 1)])
    with pytest.raises(feed.SetupError, match="photos: more than 50"):
        fiche.parse(f'fiche = 1\nname = "pond"\nusage = "company"\nphotos = {many}\n')


def test_a_fiche_collects_them_holds_their_feed_and_a_replay_reads_them_again(tmp_path, monkeypatch, capsys):
    f, web = fiche.parse(FICHE), Web(answer(photo("a")))
    seen = fiche.preview(f, tmp_path, {})
    assert seen["photos"] == [HERON] and any("commons.json" in p for p in seen["writes"]) and not web.asked
    said, good = fiche.run(f, tmp_path, lambda at: live(tmp_path, web, at), NOW, {})
    assert good and said["photos"]["categories"][HERON]["rows"] == 1
    assert fiche.held_by(tmp_path, "photos") == "pond"
    other = fiche.parse(FICHE.replace('"pond"', '"lake"'))
    with pytest.raises(feed.SetupError, match="the photos of this folder come from the fiche pond"):
        fiche.preview(other, tmp_path, {})
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    assert cli.main(["replay", said["photos"]["run"]]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["records"][f"commons:{HERON}"] == held(tmp_path)


def test_a_fiche_says_when_a_category_failed(tmp_path):
    said, good = fiche.run(fiche.parse(FICHE), tmp_path,
                           lambda at: live(tmp_path, Web(raw.FetchError("down")), at), NOW, {})
    assert not good and said["photos"]["categories"][HERON]["fault"] == "down"


def kind_of_file(name, mime, media, **more):
    return photo(name, mime=mime, media=media, **more)


ENGINE = kind_of_file("engine", "application/ogg", "AUDIO", duration=12.5, width=0, height=0, thumburl=None)
FLIGHT = kind_of_file("flight", "video/webm", "VIDEO", duration=40, thumburl="https://up.example/flight.jpg")
GUIDE = kind_of_file("guide", "application/pdf", "OFFICE", pagecount=9)
MIXED = answer(photo("a"), ENGINE, FLIGHT, GUIDE, kind_of_file("old", "application/ogg", "VIDEO"),
               kind_of_file("score", "audio/midi", "AUDIO"))


def of(root, topic):
    return json.loads((root / f"etl/shared/open/{topic}/commons.json").read_text(encoding="utf-8"))["records"]


@pytest.mark.parametrize(("kind", "topic", "titles"), [
    (commons.PHOTOS, "photos", ["a.jpg"]), (commons.SOUNDS, "sons", ["engine.jpg"]),
    (commons.VIDEOS, "videos", ["flight.jpg", "old.jpg"]), (commons.DOCUMENTS, "documents", ["guide.jpg"])])
def test_each_kind_takes_its_own_files_of_a_category(tmp_path, kind, topic, titles):
    said = commons.run(tmp_path, live(tmp_path, Web(MIXED)), NOW, [HERON], kind)
    assert not commons.failed(said) and [r["title"] for r in of(tmp_path, topic)] == titles


def test_a_record_says_what_its_kind_needs(tmp_path):
    for kind in commons.KINDS:
        commons.run(tmp_path, live(tmp_path, Web(MIXED)), NOW, [HERON], kind)
    sound, video, guide = of(tmp_path, "sons")[0], of(tmp_path, "videos")[0], of(tmp_path, "documents")[0]
    assert (sound["seconds"], sound["bytes"], sound["author"]) == (12.5, 9000, "A. Wren")
    assert not {"still", "small", "width", "note"} & set(sound)
    assert (video["seconds"], video["still"], video["width"]) == (40, "https://up.example/flight.jpg", 4000)
    assert guide["pages"] == 9 and "seconds" not in guide


def test_a_recording_in_the_public_domain_comes_with_a_warning(tmp_path):
    old = kind_of_file("aria", "audio/flac", "AUDIO", licence="Public domain")
    commons.run(tmp_path, live(tmp_path, Web(answer(old))), NOW, [HERON], commons.SOUNDS)
    assert "its recording each have their own rights" in of(tmp_path, "sons")[0]["note"]


def ask(root, topic, *refs):
    feed.write_json(root / f"pond/shared/wants/{topic}/commons.json",
                    {"v": 1, "topic": f"{topic}/commons", "refs": list(refs)})


@pytest.mark.parametrize(("ref", "name"), [
    ("commons:Pond_Heron", "Pond Heron"), ("commons:Pond_=28bird=29", "Pond (bird)"),
    ("commons:H=C3=A9ron", "Héron"), ("commons:H=C3ron", None), ("commons:A=7CB", None), ("other:Heron", None),
    ("commons:_Heron", None)])
def test_an_app_names_a_category_in_a_reference(ref, name):
    assert commons.category_of(ref) == name and feed.REF.match(ref)


APPS = 'fiche = 1\nname = "pond"\nusage = "company"\napps = true\n'


def test_the_apps_ask_for_sounds_and_a_wrong_want_is_said(tmp_path):
    f, web = fiche.parse(FICHE.replace("photos", "sounds") + "apps = true\n"), Web(answer(ENGINE))
    ask(tmp_path, "sons", "commons:Engines", "commons:A=7CB")
    assert fiche.preview(f, tmp_path, {})["sounds"] == ["Engines", HERON]
    said, good = fiche.run(f, tmp_path, lambda at: live(tmp_path, web, at), NOW, {})
    assert set(said["sounds"]["categories"]) == {"Engines", HERON} and "photos" not in said
    assert not good and list(said["sounds"]["faults"]) == ["commons:A=7CB"]


def test_a_want_that_cannot_be_read_is_said_even_alone(tmp_path):
    ask(tmp_path, "videos", "commons:A=7CB")
    said, good = fiche.run(fiche.parse(APPS), tmp_path, lambda at: live(tmp_path, Web(raw.FetchError("down")), at),
                           NOW, {})
    assert not good and "commons:A=7CB" in said["videos"]["faults"]


def test_more_categories_than_the_most_are_said(tmp_path):
    said = run(tmp_path, Web(answer(photo("a"))), categories=[f"Heron {i}" for i in range(commons.MAX_CATEGORIES + 1)])
    assert said["faults"] == {"Heron 50": "more than 50 categories"} and commons.failed(said)


def test_a_replay_knows_the_kind(tmp_path, monkeypatch, capsys):
    said = commons.run(tmp_path, live(tmp_path, Web(MIXED)), NOW, [HERON], commons.VIDEOS)
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    assert cli.main(["replay", said["run"]]) == 0
    assert json.loads(capsys.readouterr().out)["records"][f"commons-videos:{HERON}"] == of(tmp_path, "videos")
