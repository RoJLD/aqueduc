"""Reading a listed site, on an invented one served on this computer: no test reaches the network."""

import dataclasses
import datetime as dt
import functools
import hashlib
import http.server
import json
import pathlib
import threading

import pytest

from aqueduc import cli, crawl, daily, feed, fiche, page, robots, site
from aqueduc.raw import FetchError

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
DAY = dt.timedelta(days=1)
HOST = "https://docs.example"
OWN = '[basis]\nkind = "own-content"\nsource = "Example"\nwhat = "my pages"\n'
LICENCE = ('[basis]\nkind = "open-licence"\nsource = "Example"\nwhat = "the data"\nlicence = "CC BY-SA 4.0"\n'
           'proof = "https://docs.example/licence"\nread_on = 2026-12-01\n')
TABLE = """<html><head><title>Values &amp; co</title></head><body><h1>Pump</h1>
<table class="specs big"><tr><th>Name<th>Value<tr><td>Bolt <b>A</b><td>10 Nm<tr><td>Oil<td></table>
<a href="/guide/two#part">two</a> <a href="/private/x">x</a> <a href="https://elsewhere.example/">out</a>
<a rel="nofollow" href="/guide/hidden">h</a> <a href="?page=2">q</a></body></html>"""


def agreement(tmp_path, more="", until="2027-12-01"):
    paper = tmp_path / "agreement.pdf"
    paper.write_bytes(b"signed")
    return ('max_pages = 50\nmax_mb = 10\n[basis]\nkind = "agreement"\nsource = "Example"\nwhat = "the guide"\n'
            f'given_by = "Example"\ngiven_on = 2026-12-01\nuntil = {until}\n'
            f'document = {json.dumps(str(paper))}\n{more}')


def toml(tail=OWN, host=HOST, **over):
    top = {"site": 1, "name": "docs", "start": [f"{host}/guide/"], "follow": ["/guide/"], "keep": ["html", "pdf"],
           "usage": "personal", **over}
    return "\n".join(f"{k} = {json.dumps(v)}" for k, v in top.items() if v is not None) + "\n" + tail


class Site:
    """An invented site: what each path answers, and what was asked of it."""

    def __init__(self, pages=None, **more):
        self.pages = {"/guide/": TABLE, "/guide/two": "<title>Two</title>", **(pages or {}), **more}
        self.asked, self.heads = [], []

    def __call__(self, url, headers, most, wanted):
        path = "/" + url.split("/", 3)[3]
        self.asked.append(path)
        self.heads.append(headers)
        got = self.pages.get(path, (404, {}, b""))
        if isinstance(got, Exception):
            raise got
        status, said, body = got if isinstance(got, tuple) else (200, {}, got)
        said = {"content-type": "text/html; charset=utf-8", **said}
        body = body.encode() if isinstance(body, str) else body
        if len(body) > most:
            raise FetchError("too long")
        return crawl.Answer(status, said, body if status == 200 and wanted(crawl.kind_of(said)) else None)

    def seen(self):
        return [p for p in self.asked if p not in ("/robots.txt", "/.well-known/tdmrep.json")]


def go(root, web, text=None, now=NOW, slept=None):
    slept = [] if slept is None else slept
    return crawl.run(root, site.parse(text or toml()), now, web, clock=lambda: now, sleep=slept.append)


def records(root, usage="personal"):
    raw = json.loads((root / f"etl/shared/{usage}/web/docs.json").read_text(encoding="utf-8"))
    return {r["url"].removeprefix(HOST): r for r in raw["records"]}


def log(root):
    return [json.loads(x) for x in (root / "etl/web/docs/log.jsonl").read_text(encoding="utf-8").splitlines()]


# The list of sites


def test_a_site_without_a_file_is_refused_and_nothing_is_there_by_default(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    assert cli.main(["site", "list"]) == 0 and json.loads(capsys.readouterr().out) == {}
    for name in ("docs", "https://docs.example/", "../x"):
        assert cli.main(["site", "run", name]) == 2
        assert "not on the list" in capsys.readouterr().err
    assert cli.main(["site", "run"]) == 2


@pytest.mark.parametrize(("text", "why"), [
    (toml(tail=""), "by what right"),
    (toml(tail='[basis]\nkind = "it is on the web"\n'), "by what right"),
    (toml(tail='[basis]\nkind = "own-content"\nsource = "x"\n'), "basis.what: needed"),
    (toml(tail=OWN + "mining = true\n"), "basis.mining: not known for own-content"),
    (toml(tail=LICENCE.replace("https://docs.example/licence", "seen it")), "basis.proof"),
    (toml(tail=LICENCE.replace("BY-SA", "BY-NC"), usage="open"), "includes companies"),
    (toml(tail=LICENCE.replace("2026-12-01", '"yesterday"')), "basis.read_on: a date"),
    (toml(tail='[basis]\nkind = "agreement"\nsource = "x"\nwhat = "y"\n'), "basis.document: needed"),
    (toml(tail='[basis]\nkind = "agreement"\nsource = "x"\nwhat = "y"\n'), "from 1 to 5000, as agreed"),
    (toml(tail=OWN, follow=None), "follow: a list of texts, one at least"),
    (toml(tail=OWN, follow=["guide", "/a/../b"]), "'/a/../b' is not a path"),
    (toml(host="http://docs.example"), "not an https address"),
    (toml(start=[f"{HOST}/guide/", "https://other.example/guide/"]), "one address a file"),
    (toml(start=["https://user@docs.example/"]), "not an https address"),
    (toml(pause=0), "pause: a whole number from 2"), (toml(max_pages=True), "max_pages"),
    (toml(keep=["exe"]), "'exe' is not one of"), (toml(proxy="x"), "proxy: not known"),
    (toml(name="Docs"), "name:"), (toml(usage="all"), "usage:"), (toml(queries=1), "queries:"),
    (toml(contact="a)\n"), "contact:"), (toml(site=2), "format 1"), ("[", "not TOML"),
    (toml(tail=OWN + '[fields]\na = "h1 > b"\nb = "@"\nc = ""\n'), "fields.a: not read here: '>'"),
    (toml(tail=OWN + '[rows]\neach = "tr"\n'), "one column at least"),
    (toml(tail="fields = 1\n" + OWN), "fields: a table")])
def test_a_file_that_does_not_say_enough_is_refused(text, why):
    with pytest.raises(feed.SetupError) as e:
        site.parse(text)
    assert why in str(e.value)


def test_an_agreement_is_personal_and_needs_its_document(tmp_path):
    with pytest.raises(feed.SetupError, match="given to one person"):
        site.parse(toml(agreement(tmp_path), usage="open"))
    text, web = toml(agreement(tmp_path)), Site()
    (tmp_path / "agreement.pdf").unlink()
    with pytest.raises(feed.SetupError, match="agreement is not there"):
        go(tmp_path, web, text)
    assert web.asked == []


def test_after_its_last_day_nothing_is_asked_and_the_apps_are_given_nothing(tmp_path):
    text = toml(agreement(tmp_path, until="2026-12-05"))
    assert go(tmp_path, Site(), text)["kept"] == 2
    assert records(tmp_path)["/guide/two"]["until"] == "2026-12-05"
    web = Site()
    assert "ended on 2026-12-05" in go(tmp_path, web, text, NOW + DAY)["fault"]
    assert web.asked == [] and records(tmp_path) == {}


def test_the_examples_are_read(tmp_path):
    for path in (pathlib.Path(__file__).parents[1] / "examples/sites").glob("*.toml"):
        text = path.read_text(encoding="utf-8")
        text = text.replace('"/full/path/of/the/agreement.pdf"', json.dumps(str(tmp_path / "a.pdf")))  # Windows' own
        assert site.parse(text).name == path.stem


# What a site says to programs


def test_robots_txt_is_read_as_its_standard_says():
    said = robots.parse("""\ufeffUser-agent: *
Disallow: /
User-agent: otherbot
User-Agent: Aqueduc/9 # us
Disallow: /a/
Allow: /a/b
Disallow: /*.pdf$
Disallow: /caf%C3%A9
Disallow:
Crawl-delay: 20
Crawl-delay: soon
Sitemap: https://docs.example/map.xml
nonsense""")
    for path, good in {"/": True, "/a/x": False, "/a/b/c": True, "/x.pdf": False, "/x.pdf?y": True, "/café": False,
                       "/caf%c3%a9": False}.items():
        assert said.allows(path) is good, path
    assert said.delay == 20
    assert not robots.parse("User-agent: *\nDisallow: /").allows("/x") and robots.parse("").allows("/x")
    assert robots.parse("User-agent: *\nDisallow: /a\nAllow: /a").allows("/a")


def test_a_pattern_is_read_in_little_time():
    assert robots.matches("/a*b*c", "/a1b2c3") and not robots.matches("/a*b*c$", "/a1b2c3")
    assert robots.matches("/a$", "/a") and not robots.matches("/ab*b$", "/ab")
    assert not robots.matches("/" + "a*" * 5000 + "b", "/" + "a" * 5000)


@pytest.mark.parametrize(("line", "path", "reserved"), [
    ("Content-Signal: search=yes, ai-train=no", "/x", True), ("Content-Signal: search=no, ai-train=yes", "/x", False),
    ("Content-Usage: train-ai=n", "/x", True), ("Content-Usage: /ok/ train-ai=n", "/x", False),
    ("Content-Usage: /ok/ train-ai=n", "/ok/x", True)])
def test_a_reservation_in_robots_txt(line, path, reserved):
    assert bool(robots.parse(f"User-agent: *\n{line}\nUser-agent: aqueduc\nAllow: /").reserves(path)) is reserved


@pytest.mark.parametrize("raw", [b"<html>not found", b"{}", b"3", b"[1]", b'[{"location": "/x"}]',
                                 b'[{"location": "/x", "tdm-reservation": 0}]', b"[" * 100_000])
def test_a_tdmrep_file_that_reserves_nothing(raw):
    assert robots.tdm_reserves(robots.tdmrep(raw), "/x") is None


@pytest.mark.parametrize(("headers", "body"), [
    ({"tdm-reservation": "1"}, ""), ({"x-robots-tag": "noai"}, ""), ({"x-robots-tag": "aqueduc: noarchive"}, ""),
    ({"content-usage": "train-ai=n"}, ""), ({"x-robots-tag": "max-snippet: 5, noindex"}, ""),
    ({}, '<meta name="TDM-Reservation" content="1">'), ({}, '<meta name="robots" content="nofollow, NoArchive">'),
    ({}, '<script type="application/ld+json">{"isAccessibleForFree": "False"}</script>')])
def test_a_page_that_reserves_itself_is_not_kept(tmp_path, headers, body):
    web = Site({"/guide/two": (200, headers, body)})
    assert go(tmp_path, web)["kept"] == 1
    assert list(records(tmp_path)) == ["/guide/"] and len(list((tmp_path / "etl/files/personal").iterdir())) == 1


def test_what_is_said_to_another_program_is_not_for_this_one(tmp_path):
    assert go(tmp_path, Site({"/guide/two": (200, {"x-robots-tag": "otherbot: noindex, noai"}, "x")}))["kept"] == 2


def test_an_agreement_on_mining_lifts_the_reservation_and_never_robots_txt(tmp_path):
    pages = {"/.well-known/tdmrep.json": '[{"location": "/*", "tdm-reservation": 1}]',
             "/robots.txt": "User-agent: *\nDisallow: /guide/two"}
    web = Site(pages)
    assert go(tmp_path, web, toml(agreement(tmp_path)))["left"] == {"tdmrep.json reserves it": 1}
    assert web.seen() == []
    assert go(tmp_path, web, toml(agreement(tmp_path, "mining = true\n")))["kept"] == 1
    assert web.seen() == ["/guide/"]


def test_a_site_whose_rules_cannot_be_read_is_not_read(tmp_path):
    away = (301, {"location": "https://elsewhere.example/robots.txt"}, "")
    for bad in ((500, {}, ""), (403, {}, ""), FetchError("cut"), away, (302, {"location": "/robots.txt"}, "")):
        web = Site({"/robots.txt": bad})
        (tmp_path / "etl/web/docs/state.json").unlink(missing_ok=True)
        assert "fault" in go(tmp_path, web) and web.seen() == []
    assert go(tmp_path, Site({"/robots.txt": (301, {"location": "/r"}, ""), "/r": ""}), now=NOW + 2 * DAY)["kept"] == 2


# The reading


def test_the_pages_the_values_and_the_log(tmp_path):
    slept = []
    web = Site({"/robots.txt": "User-agent: *\nCrawl-delay: 9"})
    text = toml(LICENCE + 'conditions = "quote it"\n[fields]\nname = "h1"\nnone = "h2"\nlink = "a @href"\n[rows]\n'
                'each = "table.specs tr"\nname = "td:nth-child(1)"\nvalue = "td:nth-child(2)"\n',
                usage="open", contact="+https://me.example")
    report = go(tmp_path, web, text, slept=slept)
    assert (report["asked"], report["new"], report["kept"]) == (2, 2, 2) and "fault" not in report
    assert web.seen() == ["/guide/", "/guide/two"] and slept == [9, 9, 9]
    assert all(h["User-Agent"].startswith("aqueduc/") and "me.example" in h["User-Agent"] for h in web.heads)
    r = records(tmp_path, "open")["/guide/"]
    assert r["fields"] == {"name": "Pump", "none": None, "link": "/guide/two#part"} and r["title"] == "Values & co"
    assert r["rows"] == [{"name": "Bolt A", "value": "10 Nm"}, {"name": "Oil", "value": None}]
    assert (r["licence"], r["conditions"], r["basis"]) == ("CC BY-SA 4.0", "quote it", "open-licence")
    assert (tmp_path / "etl/files/open" / r["sha256"]).read_text() == TABLE
    assert hashlib.sha256(TABLE.encode()).hexdigest() == r["sha256"] and records(tmp_path) == {}
    lines = log(tmp_path)
    assert lines[0]["basis"]["proof"].startswith("https://") and "ends" in lines[-1]
    assert [x["asked"].removeprefix(HOST) for x in lines if "asked" in x] == web.asked


def test_a_page_is_asked_again_after_a_week_and_only_for_what_changed(tmp_path):
    first = (200, {"etag": '"1"', "last-modified": "Tue, 01 Dec 2026 10:00:00 GMT"}, TABLE)
    go(tmp_path, Site({"/guide/": first}))
    web = Site()
    assert go(tmp_path, web, now=NOW + DAY)["kept"] == 2 and web.seen() == []
    web = Site({"/guide/": (304, {}, ""), "/guide/two": "<title>Changed</title>"})
    assert go(tmp_path, web, now=NOW + 8 * DAY)["new"] == 1
    assert web.heads[2]["If-None-Match"] == '"1"' and web.heads[2]["If-Modified-Since"].startswith("Tue")
    got = records(tmp_path)
    assert got["/guide/"]["event_time"] == "2026-12-01T10:00:00Z" and got["/guide/two"]["title"] == "Changed"
    same = Site({"/guide/": (304, {"tdm-reservation": "1"}, ""), "/guide/two": "<title>Changed</title>"})
    assert go(tmp_path, same, now=NOW + 16 * DAY)["new"] == 0
    assert list(records(tmp_path)) == ["/guide/two"]


def test_a_page_withdrawn_or_refused_since_leaves_the_feed(tmp_path):
    go(tmp_path, Site())
    web = Site({"/robots.txt": "User-agent: *\nDisallow: /guide/two"})
    assert go(tmp_path, web, now=NOW + DAY)["left"] == {"robots.txt refuses it": 1}
    assert list(records(tmp_path)) == ["/guide/"]
    go(tmp_path, Site(), now=NOW + 2 * DAY)
    assert go(tmp_path, Site({"/guide/two": (410, {}, "")}), now=NOW + 10 * DAY)["left"] == {"gone": 1}
    go(tmp_path, Site({"/guide/": "no link"}), now=NOW + 20 * DAY)
    assert list(records(tmp_path)) == ["/guide/"]


@pytest.mark.parametrize(("answer", "wait"), [
    ((403, {}, ""), DAY), ((429, {"retry-after": str(3 * 86400)}, ""), 3 * DAY),
    ((503, {"retry-after": "Tue, 08 Dec 2026 06:00:00 GMT"}, ""), 3 * DAY), ((429, {"retry-after": "x"}, ""), DAY),
    ((200, {"cf-mitigated": "challenge"}, "prove it"), DAY)])
def test_a_refusal_ends_the_reading_and_is_not_gone_round(tmp_path, answer, wait):
    web = Site({"/guide/": answer})
    assert "refuses" in go(tmp_path, web)["fault"] and web.seen() == ["/guide/"]
    web = Site()
    assert "not before" in go(tmp_path, web, now=NOW + wait - dt.timedelta(seconds=1))["fault"] and web.asked == []
    assert go(tmp_path, web, now=NOW + wait)["kept"] == 2


def test_a_page_that_fails_keeps_its_last_copy_and_three_in_a_row_end_the_reading(tmp_path):
    go(tmp_path, Site())
    report = go(tmp_path, Site({"/guide/two": FetchError("cut")}), now=NOW + 8 * DAY)
    assert report["kept"] == 2 and report["left"] == {"cut": 1}
    assert go(tmp_path, Site(), now=NOW + 9 * DAY)["left"] == {}
    many = "".join(f'<a href="{i}">' for i in range(5))
    web = Site({"/guide/": many, **{f"/guide/{i}": (500, {}, "") for i in range(5)}})
    assert "3 faults" in go(tmp_path, web, now=NOW + 20 * DAY)["fault"] and len(web.seen()) == 4


def test_the_limits_hold_and_the_next_run_goes_on(tmp_path):
    pages = {"/guide/": "".join(f'<a href="{i}">' for i in range(5)), **{f"/guide/{i}": f"{i}" for i in range(5)}}
    text = toml(max_pages=3)
    report = go(tmp_path, Site(pages), text)
    assert (report["asked"], report["kept"]) == (3, 3) and "limit" in report["note"] and "fault" not in report
    report = go(tmp_path, Site(pages), text, NOW + DAY)
    assert report["asked"] == 3 and report["kept"] == 3 and report["left"] == {"max_pages are kept already": 3}


def test_only_the_paths_and_types_of_the_file_are_read(tmp_path):
    web = Site({"/guide/": '<base href="/guide/in/"><a href="a.pdf"><a href="b.zip"><a href="../../etc">'
                           '<a href="/guide/no/x"><a href="/guide/%2e%2e/private"><a href="mailto:x@y.example"><a href="http://[">',
                "/guide/in/a.pdf": (200, {"content-type": "application/pdf"}, b"%PDF"),
                "/guide/in/b.zip": (200, {"content-type": "application/zip"}, b"PK")})
    report = go(tmp_path, web, toml(skip=["/guide/no/"]))
    assert web.seen() == ["/guide/", "/guide/in/a.pdf", "/guide/in/b.zip"]
    assert report["left"] == {"application/zip: not in keep": 1}
    assert records(tmp_path)["/guide/in/a.pdf"]["type"] == "application/pdf"


def test_a_redirection_is_a_link_like_another(tmp_path):
    web = Site({"/guide/": (302, {"location": "https://login.example/"}, "")})
    assert go(tmp_path, web)["kept"] == 0 and web.seen() == ["/guide/"]
    web = Site({"/guide/": (302, {"location": "two"}, "")})
    assert go(tmp_path, web, now=NOW + 8 * DAY)["kept"] == 1 and web.seen() == ["/guide/", "/guide/two"]


def test_a_sitemap_may_be_a_start(tmp_path):
    web = Site({"/guide/map.xml": (200, {"content-type": "text/xml"}, f"<urlset><loc>{HOST}/guide/two?a=1&amp;b</loc>"),
                "/guide/two?a=1&b": "x"})
    go(tmp_path, web, toml(start=[f"{HOST}/guide/map.xml"], queries=True))
    assert list(records(tmp_path)) == ["/guide/two?a=1&b"]


def test_a_state_that_cannot_be_read_is_left_as_it_is(tmp_path):
    path = tmp_path / "etl/web/docs/state.json"
    path.parent.mkdir(parents=True)
    path.write_text("{")
    with pytest.raises(feed.SetupError, match="left as it is"):
        go(tmp_path, Site())
    assert path.read_text() == "{"


# The page


def test_what_a_selector_finds():
    top = page.tree("<div id=main><p class='a b'>one<p>two<br>three</div>"
                    "<ul><li>x<li data-k=v>y</ul><script>no</script></b>")
    for raw, value in {"#main p": "one", "p.a.b": "one", "p:nth-child(2)": "two three", "li[data-k=v]": "y",
                       'li[data-k="v"]': "y", "li[data-k] @data-k": "v", "ul p": None, "*": "one two three",
                       "div": "one two three", "script": None, "li @nothing": None}.items():
        assert page.selector(raw).value(top) == value, raw
    assert page.decode("é".encode("latin-1"), "text/html; charset=latin-1") == "é"
    assert page.decode(b'<meta charset="latin-1">\xe9', "text/html")[-1] == "é"
    assert page.decode("é".encode(), "text/html; charset=nothing") == "é"


def test_a_page_of_many_lines_is_cut_and_says_so(monkeypatch):
    monkeypatch.setattr(page, "MAX_ROWS", 2)
    got = page.extract(page.tree("<ul>" + "<li>x" * 3), {}, page.selector("li"), {"a": page.selector("@id")})
    assert got == {"rows": []}
    got = page.extract(page.tree("<ul>" + "<li id=1>" * 3), {}, page.selector("li"), {"a": page.selector("@id")})
    assert got == {"rows": [{"a": "1"}, {"a": "1"}], "rows_cut": True}


# On a real server of this computer


@pytest.fixture
def served():
    class Handler(http.server.BaseHTTPRequestHandler):
        pages = {"/robots.txt": (200, "text/plain", b"User-agent: *\nDisallow: /guide/closed"),
                 "/guide/": (200, "text/html", b'<title>Here</title><a href="a.pdf"><a href="closed">'
                              b'<a href="go"><a href="z">'),
                 "/guide/a.pdf": (200, "application/pdf", b"%PDF"), "/guide/go": (302, "text/html", b""),
                 "/guide/z": (200, "text/html", b"zip")}
        asked: list = []

        def do_GET(self):  # noqa: N802
            self.asked.append((self.path, self.headers["User-Agent"], self.headers["Cookie"]))
            status, kind, body = self.pages.get(self.path, (404, "text/plain", b""))
            self.send_response(status)
            self.send_header("Content-Type", kind)
            if status == 302:
                self.send_header("Location", "http://127.0.0.1:1/other")
            if self.path == "/guide/z":
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", Handler.asked
    server.shutdown()
    server.server_close()


def test_the_command_reads_a_site_of_this_computer(tmp_path, monkeypatch, capsys, served):
    host, asked = served
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    monkeypatch.setattr(crawl, "run", functools.partial(crawl.run, sleep=lambda s: None))
    folder = tmp_path / "etl/sites"
    folder.mkdir(parents=True)
    (folder / "docs.toml").write_text(toml(host=host), encoding="utf-8")
    (folder / "bad.toml").write_text("site = 1", encoding="utf-8")
    (folder / "other.toml").write_text(toml(host=host), encoding="utf-8")
    assert cli.main(["site", "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["docs"]["may_be_read"] and not listed["bad"]["may_be_read"]
    assert "called other" in listed["other"]["fault"]
    assert cli.main(["site", "preview", "docs"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["at_most"]["pages"] == 100 and "contact is not set" in " ".join(said["notes"])
    assert asked == [] and not (tmp_path / "etl/web").exists()
    assert cli.main(["site", "run", "docs"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["kept"] == 2 and report["left"]["robots.txt refuses it"] == 1
    assert "a compressed answer, which was not asked for" in report["left"]
    assert [p for p, *_ in asked][:2] == ["/robots.txt", "/.well-known/tdmrep.json"]
    assert "/guide/closed" not in [p for p, *_ in asked]
    assert all(agent.startswith("aqueduc/") and cookie is None for _, agent, cookie in asked)


def test_the_preview_says_what_is_missing(tmp_path):
    one = site.parse(toml(agreement(tmp_path, until="2026-12-01"), contact="+https://me.example"))
    (tmp_path / "agreement.pdf").unlink()
    notes = " ".join(crawl.preview(tmp_path, dataclasses.replace(one), NOW)["notes"])
    assert "ended on" in notes and "agreement is not there" in notes and "contact" not in notes


def test_http_is_for_this_computer_alone_and_a_dead_address_is_a_fault():
    for url in ("http://docs.example/", "ftp://127.0.0.1/", "http://127.0.0.1:1/"):
        with pytest.raises(FetchError):
            crawl.http_ask(url, {}, 10, lambda kind: True)


# The sites of a fiche, read by its daily pass.

def listed(root, text, name="docs"):
    path = root / f"etl/sites/{name}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def passing(root, monkeypatch, web, usage="personal", sites=("docs",), times=None):
    """One daily pass over these sites; ``times``: what the clock says, one after the other, then its last."""
    left = list(times or [NOW])
    real = crawl.run
    monkeypatch.setattr(crawl, "run", lambda *a, **k: real(*a, ask=web, sleep=lambda _: None, **k))
    f = fiche.parse(f'fiche = 1\nname = "pond"\nusage = "{usage}"\nsites = {json.dumps(list(sites))}\n')
    return fiche.run(f, root, None, NOW, {}, clock=lambda: left.pop(0) if len(left) > 1 else left[0])


def test_a_fiche_reads_its_sites(tmp_path, monkeypatch):
    listed(tmp_path, toml())
    said, good = passing(tmp_path, monkeypatch, Site())
    assert good and said["sites"]["docs"]["kept"] == 2 and "/guide/" in records(tmp_path)


def test_a_site_with_a_fault_leaves_the_others_and_the_daily_report_names_it(tmp_path, monkeypatch):
    listed(tmp_path, toml())
    said, good = passing(tmp_path, monkeypatch, Site(), sites=("absent", "docs"))
    assert not good and "not on the list" in said["sites"]["absent"]["fault"] and said["sites"]["docs"]["kept"] == 2
    assert list(daily._faults(said["sites"])) == ["absent"]


def test_a_company_never_reads_a_personal_site(tmp_path, monkeypatch):
    listed(tmp_path, toml())
    web = Site()
    said, good = passing(tmp_path, monkeypatch, web, usage="company")
    assert not good and "personal use alone" in said["sites"]["docs"]["fault"] and not web.asked


def test_a_pass_ends_in_time_and_the_next_one_goes_on(tmp_path, monkeypatch):
    listed(tmp_path, toml())
    listed(tmp_path, toml(name="more"), "more")
    late = NOW + fiche.SITES_TIME
    said, good = passing(tmp_path, monkeypatch, Site(), sites=("docs", "more"), times=[NOW, NOW, late])
    assert good and "time of this pass" in said["sites"]["docs"]["note"] and said["sites"]["more"]["asked"] == 0


def test_a_preview_shows_the_sites_and_asks_nothing(tmp_path):
    listed(tmp_path, toml())
    f = fiche.parse('fiche = 1\nname = "pond"\nusage = "personal"\nsites = ["docs", "absent"]\n')
    seen = fiche.preview(f, tmp_path, {})["sites"]
    assert seen["docs"]["address"] == HOST and "fault" in seen["absent"]
    assert not (tmp_path / "etl/web").exists()


def test_a_wrong_name_of_site_is_refused():
    with pytest.raises(feed.SetupError, match="sites: '../x' is not the name"):
        fiche.parse('fiche = 1\nname = "pond"\nusage = "personal"\nsites = ["../x"]\n')
