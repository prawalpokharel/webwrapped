"""Tests for which sites are named and what counts as a visit. All data here is made up.

The browser databases in this file are built from the table definitions in
tests/fixtures, which follow the real browsers' layouts, and filled with plain
INSERT statements, so the readers are not only tested against files written by
webwrapped's own demo writer.
"""

import json
import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from webwrapped import browsers, cards, cli
from webwrapped.browsers import (
    CORE_DATA_EPOCH_OFFSET,
    WEBKIT_EPOCH_OFFSET,
    Source,
    Visit,
    read_source,
)
from webwrapped.demo import write_chromium
from webwrapped.domains import (
    LOCAL,
    PUBLIC,
    USER_NAMED,
    can_name,
    category_of,
    host_kind,
    is_sensitive,
    never_named,
    well_known_sites,
)
from webwrapped.slides import build_slides, clean_text
from webwrapped.stats import HideRule, compute_stats

FIXTURES = Path(__file__).parent / "fixtures"
T0 = datetime(2025, 3, 3, 12, 0)


def v(when, url):
    return Visit(when.timestamp(), url, "", "Chrome")


def many(url, count, start=T0):
    return [v(start + timedelta(minutes=45 * i), url) for i in range(count)]


def named_in(stats):
    return json.dumps(stats) + json.dumps(build_slides(stats))


# ---------------------------------------------------------------------------
# 1. Only well-known public sites are named
# ---------------------------------------------------------------------------

PRIVATE_HOSTS = [
    "jira.corp.acme.internal",
    "localhost:3000",
    "192.168.1.1",
    "[::1]:8080",
    "intranet",
    "printer.local",
    "janedoe.github.io",
    "my-side-project.vercel.app",
    "acme-backups.s3.amazonaws.com",
    "janes-candles.myshopify.com",
    "janedoe.blogspot.com",
    "macbook.tail1234.ts.net",
]


@pytest.mark.parametrize("host", PRIVATE_HOSTS)
@pytest.mark.parametrize("show_all", [False, True])
@pytest.mark.parametrize("use_blocklist", [True, False])
def test_private_hosts_are_never_named(host, show_all, use_blocklist):
    visits = many(f"http://{host}/board", 40) + many("https://www.wikipedia.org/wiki/Moth", 3)
    stats = compute_stats(visits, year=2025, show_all=show_all, use_blocklist=use_blocklist,
                          include_searches=True)
    text = named_in(stats)
    for piece in ("acme", "localhost", "192.168", "::1", "intranet", "printer", "janedoe",
                  "side-project", "candles", "tail1234"):
        assert piece not in text
    assert stats["total_visits"] == 43  # still counted
    assert stats["unique_sites"] == 2
    assert stats["other_site_count"] == 1
    assert [row["site"] for row in stats["top_sites"]] == ["wikipedia.org"]


def test_host_kinds():
    assert host_kind("www.wikipedia.org") == PUBLIC
    assert host_kind("janedoe.github.io") == USER_NAMED
    assert host_kind("shop.myshopify.com") == USER_NAMED
    for host in ("localhost", "192.168.1.1", "[::1]", "intranet", "nas.local",
                 "jira.corp.acme.internal"):
        assert host_kind(host) == LOCAL
        assert never_named(host)
        assert not can_name(host, show_all=True)


def test_unknown_public_site_needs_show_all():
    visits = many("https://www.smalltown-bakery-example.com/menu", 30)
    visits += many("https://github.com/python/cpython", 5)
    stats = compute_stats(visits, year=2025)
    assert "bakery" not in named_in(stats)
    assert [row["site"] for row in stats["top_sites"]] == ["github.com"]
    assert stats["named_site_count"] == 1 and stats["other_site_count"] == 1

    shown = compute_stats(visits, year=2025, show_all=True)
    assert shown["top_sites"][0] == {"site": "smalltown-bakery-example.com", "visits": 30}
    assert shown["show_all"] is True


def test_show_all_still_hides_sensitive_sites():
    visits = many("https://www.indeed.com/jobs", 30) + many("https://github.com/", 5)
    stats = compute_stats(visits, year=2025, show_all=True)
    assert "indeed" not in named_in(stats)


def test_other_sites_are_summed_on_the_top_sites_slide():
    visits = many("https://github.com/", 5)
    for index in range(7):
        visits += many(f"https://tiny-site-{index}-example.org/", 2)
    stats = compute_stats(visits, year=2025)
    slide = next(s for s in build_slides(stats) if s["key"] == "top-sites")
    assert slide["note"] == "and 7 other sites"
    assert "tiny-site" not in json.dumps(slide)


def test_rewatched_page_on_an_unnamed_site_keeps_its_site_private():
    visits = many("https://tiny-site-example.org/the-page", 9)
    stats = compute_stats(visits, year=2025)
    assert stats["most_rewatched"] == {"site": None, "count": 9}
    assert "tiny-site" not in named_in(stats)


SENSITIVE_EXAMPLES = [
    "indeed.com", "glassdoor.com", "cancer.org", "samaritans.org", "bpas.org",
    "gamblersanonymous.org",
]


@pytest.mark.parametrize("site", SENSITIVE_EXAMPLES)
def test_job_and_support_sites_are_sensitive(site):
    assert is_sensitive(category_of(site))
    assert site not in well_known_sites()


def test_the_bundled_safe_list_has_nothing_it_should_not():
    sites = well_known_sites()
    assert 100 <= len(sites) <= 400
    for site in ("wikipedia.org", "github.com", "youtube.com"):
        assert site in sites
    official = {"gov", "mil", "gouv", "govt", "gob", "nhs"}
    for site in sites:
        assert host_kind(site) == PUBLIC, site
        assert not is_sensitive(category_of(site)), site
        assert not official & set(site.split(".")), site
    for site in ("github.io", "vercel.app", "blogspot.com", "myshopify.com", "pornhub.com",
                 "linkedin.com", "indeed.com"):
        assert site not in sites


# ---------------------------------------------------------------------------
# 2. Page titles are gone
# ---------------------------------------------------------------------------

def test_show_titles_option_was_removed(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--demo", "--no-open", "--show-titles"])
    assert "--show-titles" in capsys.readouterr().err


def test_titles_are_not_read_from_the_database(tmp_path):
    path = tmp_path / "History"
    write_chromium(path, [(T0, "https://example.com/", "A very private title")])
    visits = read_source(Source("Chrome", browsers.CHROMIUM, path))
    assert [visit.title for visit in visits] == [""]


# ---------------------------------------------------------------------------
# 3. --hide
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["github", "GitHub", "github.com", "https://github.com/login",
                                   "www.github.com", "gith" + "ub.com:443"])
def test_hide_accepts_the_forms_people_type(value):
    visits = many("https://github.com/a", 5) + many("https://gist.github.com/b", 5)
    visits += many("https://www.wikipedia.org/", 2)
    stats = compute_stats(visits, year=2025, hide=[value], show_all=True)
    assert "github" not in named_in(stats)
    assert stats["hide_unmatched"] == []


def test_hide_matches_a_local_host_with_a_port():
    rule = HideRule("localhost:3000")
    assert rule.matches("localhost", "localhost")
    visits = many("http://localhost:3000/", 5) + many("https://www.wikipedia.org/", 2)
    assert compute_stats(visits, year=2025, hide=["localhost:3000"])["hide_unmatched"] == []


def test_hide_word_does_not_match_inside_other_words():
    rule = HideRule("hub")
    assert rule.matches("hub.docker.com", "docker.com")
    assert not rule.matches("github.com", "github.com")  # three letters: whole parts only
    assert HideRule("flix").matches("www.netflix.com", "netflix.com")


def test_hide_that_matches_nothing_is_reported(tmp_path, capsys):
    stats = compute_stats(many("https://github.com/", 3), year=2025, hide=["gihtub.com", "github"])
    assert stats["hide_unmatched"] == ["gihtub.com"]

    cli.main(["--demo", "--year", "2025", "--no-open", "--no-cards", "--out", str(tmp_path / "o"),
              "--hide", "no-such-site.example"])
    assert "--hide no-such-site.example did not match any site" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 4. Damaged files
# ---------------------------------------------------------------------------

def test_rows_before_the_damage_are_kept(tmp_path, monkeypatch, capsys):
    path = tmp_path / "History"
    write_chromium(path, [(T0, "https://example.com/", "")])

    def half_broken(conn, bounds, browser):
        yield Visit(T0.timestamp(), "https://example.com/a", "", browser)
        yield Visit(T0.timestamp() + 60, "https://example.com/b", "", browser)
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setitem(browsers._READERS, browsers.CHROMIUM, half_broken)
    source = Source("Chrome", browsers.CHROMIUM, path)
    visits = read_source(source)
    assert len(visits) == 2 and visits.damaged

    problems = []
    results = cli._read_all([source], None, problems)
    assert len(results[0][1]) == 2
    assert "2 visits read before the damaged part were kept" in problems[0].message


def test_unreadable_file_message_says_what_happened(tmp_path):
    path = tmp_path / "History"
    path.write_bytes(b"this is not a database at all" * 400)
    source = Source("Chrome", browsers.CHROMIUM, path)
    with pytest.raises(sqlite3.Error) as caught:
        read_source(source)
    message = browsers.describe_read_error(source, caught.value)
    assert "damaged" in message and "skipped" in message
    assert "older or newer version" not in message


# ---------------------------------------------------------------------------
# 5. What counts as a page opened (real browser table layouts)
# ---------------------------------------------------------------------------

def from_schema(path, name):
    conn = sqlite3.connect(str(path))
    conn.executescript((FIXTURES / name).read_text(encoding="utf-8"))
    return conn


def webkit(when):
    return int((when.timestamp() + WEBKIT_EPOCH_OFFSET) * 1_000_000)


def test_chrome_layout_synced_redirect_and_reload_visits_are_left_out(tmp_path):
    path = tmp_path / "History"
    conn = from_schema(path, "chromium_schema.sql")
    pages = ["https://example.com/typed", "https://example.com/link", "http://example.com/old",
             "https://example.com/new", "https://example.com/phone", "https://example.com/import",
             "https://example.com/frame"]
    for number, url in enumerate(pages, start=1):
        conn.execute("INSERT INTO urls(id, url, title, visit_count, last_visit_time) "
                     "VALUES (?,?,?,1,0)", (number, url, "Title " + str(number)))
    chain_start, chain_end = 0x10000000, 0x20000000
    typed, link, subframe, reload = 1, 0, 3, 8
    server_redirect = 0x80000000
    rows = [
        # id, url, transition, device the visit came from
        (1, 1, typed | chain_start | chain_end, ""),          # counted
        (2, 2, link | chain_start | chain_end, None),         # counted
        (3, 3, link | chain_start, ""),                        # start of a redirect: a hop
        (4, 4, link | server_redirect | chain_end, ""),        # where it ended: counted
        (5, 2, reload | chain_start | chain_end, ""),          # reload
        (6, 5, link | chain_start | chain_end, "phone-guid"),  # synced from a phone
        (7, 6, link | chain_start | chain_end, ""),            # imported (visit_source 3)
        (8, 7, subframe | chain_start | chain_end, ""),        # a frame inside a page
        (9, 5, link | chain_start | chain_end, ""),            # synced (visit_source 0)
    ]
    for number, (visit_id, url_id, transition, device) in enumerate(rows):
        conn.execute(
            "INSERT INTO visits(id, url, visit_time, from_visit, transition, "
            "originator_cache_guid) VALUES (?,?,?,0,?,?)",
            (visit_id, url_id, webkit(T0 + timedelta(minutes=number)), transition, device),
        )
    conn.executemany("INSERT INTO visit_source(id, source) VALUES (?,?)", [(7, 3), (9, 0)])
    conn.commit()
    conn.close()

    visits = read_source(Source("Chrome", browsers.CHROMIUM, path), year=2025)
    assert sorted(visit.url for visit in visits) == [
        "https://example.com/link", "https://example.com/new", "https://example.com/typed"]
    assert read_source(Source("Chrome", browsers.CHROMIUM, path), year=2024) == []


def test_firefox_layout_redirect_sources_and_reloads_are_left_out(tmp_path):
    path = tmp_path / "places.sqlite"
    conn = from_schema(path, "firefox_schema.sql")
    pages = ["https://example.org/link", "http://example.org/old", "https://example.org/new",
             "https://example.org/file.zip", "https://example.org/frame"]
    for number, url in enumerate(pages, start=1):
        conn.execute("INSERT INTO moz_places(id, url, title, guid, url_hash) VALUES (?,?,?,?,0)",
                     (number, url, "Title", f"guid{number:08d}"))
    rows = [
        # id, from_visit, place, visit_type
        (1, 0, 1, 1),  # link: counted
        (2, 0, 2, 1),  # redirected away from: a hop
        (3, 2, 3, 5),  # permanent redirect target: counted
        (4, 0, 4, 7),  # download
        (5, 0, 5, 8),  # framed link
        (6, 0, 1, 9),  # reload
        (7, 0, 1, 2),  # typed: counted
    ]
    for number, (visit_id, from_visit, place, kind) in enumerate(rows):
        stamp = int((T0 + timedelta(minutes=number)).timestamp() * 1_000_000)
        conn.execute("INSERT INTO moz_historyvisits(id, from_visit, place_id, visit_date, "
                     "visit_type, session) VALUES (?,?,?,?,?,0)",
                     (visit_id, from_visit, place, stamp, kind))
    conn.commit()
    conn.close()

    visits = read_source(Source("Firefox", browsers.FIREFOX, path), year=2025)
    assert sorted(visit.url for visit in visits) == [
        "https://example.org/link", "https://example.org/link", "https://example.org/new"]


def test_safari_layout_icloud_redirect_and_failed_visits_are_left_out(tmp_path):
    path = tmp_path / "History.db"
    conn = from_schema(path, "safari_schema.sql")
    pages = ["https://example.net/here", "http://example.net/old", "https://example.net/new",
             "https://example.net/ipad", "https://example.net/failed"]
    for number, url in enumerate(pages, start=1):
        conn.execute(
            "INSERT INTO history_items(id, url, visit_count, daily_visit_counts, "
            "should_recompute_derived_visit_counts, visit_count_score) VALUES (?,?,1,?,0,100)",
            (number, url, b"\x00"))
    rows = [
        # id, item, load_successful, redirect_source, redirect_destination, origin
        (1, 1, 1, None, None, 0),  # counted
        (2, 2, 1, None, 3, 0),     # redirected on to visit 3: a hop
        (3, 3, 1, 2, None, 0),     # counted
        (4, 4, 1, None, None, 1),  # synced from another device by iCloud
        (5, 5, 0, None, None, 0),  # the page did not load
    ]
    for number, (visit_id, item, loaded, source, destination, origin) in enumerate(rows):
        stamp = (T0 + timedelta(minutes=number)).timestamp() - CORE_DATA_EPOCH_OFFSET
        conn.execute(
            "INSERT INTO history_visits(id, history_item, visit_time, title, load_successful, "
            "redirect_source, redirect_destination, origin) VALUES (?,?,?,?,?,?,?,?)",
            (visit_id, item, stamp, "Title", loaded, source, destination, origin))
    conn.commit()
    conn.close()

    visits = read_source(Source("Safari", browsers.SAFARI, path), year=2025)
    assert sorted(visit.url for visit in visits) == [
        "https://example.net/here", "https://example.net/new"]


def test_night_owl_run_is_measured_from_the_evening():
    evening = [v(datetime(2025, 6, 6, 21, 0) + timedelta(minutes=40 * i),
                 "https://www.wikipedia.org/wiki/Moth") for i in range(10)]  # ends 3:00 am
    stats = compute_stats(evening, year=2025)
    assert stats["latest_night"]["time"] == "03:00"
    assert stats["latest_night"]["date"] == "2025-06-07"
    assert stats["night_visits"] == 5  # 00:20, 01:00, 01:40, 02:20, 03:00


def test_a_long_break_ends_the_night():
    visits = [v(datetime(2025, 6, 6, 23, 0), "https://www.wikipedia.org/"),
              v(datetime(2025, 6, 7, 4, 30), "https://www.wikipedia.org/")]  # an early start
    stats = compute_stats(visits, year=2025)
    assert stats["latest_night"]["time"] == "23:00"
    assert stats["night_visits"] == 0


def test_no_night_slide_without_an_evening():
    visits = many("https://www.wikipedia.org/", 4, start=datetime(2025, 6, 6, 9, 0))
    stats = compute_stats(visits, year=2025)
    assert "latest_night" not in stats
    assert all(slide["key"] != "night" for slide in build_slides(stats))


# ---------------------------------------------------------------------------
# 6. A search repeated within one hour counts once
# ---------------------------------------------------------------------------

def search_counts(*times):
    visits = [v(when, "https://www.google.com/search?q=moth+identification") for when in times]
    stats = compute_stats(visits, year=2025, include_searches=True)
    return {row["term"]: row["count"] for row in stats["top_searches"]}


def test_search_repeat_window_is_a_rolling_hour():
    day = datetime(2025, 4, 4)
    # Two minutes apart, on either side of 11 o'clock: one search.
    assert search_counts(day.replace(hour=10, minute=59), day.replace(hour=11, minute=1)) == {
        "moth identification": 1}
    assert search_counts(day.replace(hour=10, minute=5), day.replace(hour=10, minute=55),
                         day.replace(hour=12, minute=30)) == {"moth identification": 2}


# ---------------------------------------------------------------------------
# 7. Large files: progress, year filter in the query, stale copies
# ---------------------------------------------------------------------------

def test_progress_is_reported(tmp_path, monkeypatch):
    path = tmp_path / "History"
    write_chromium(path, [(T0 + timedelta(minutes=i), f"https://example.com/{i}", "")
                          for i in range(25)])
    monkeypatch.setattr(browsers, "PROGRESS_EVERY", 10)
    monkeypatch.setattr(browsers, "BIG_FILE_BYTES", 1)
    seen = []
    read_source(Source("Chrome", browsers.CHROMIUM, path),
                progress=lambda kind, value: seen.append((kind, value)))
    assert seen[0][0] == "copy" and seen[0][1] == path.stat().st_size
    assert seen[1:] == [("rows", 10), ("rows", 20)]


def test_not_enough_disk_space_is_explained(tmp_path, monkeypatch):
    path = tmp_path / "History"
    write_chromium(path, [(T0, "https://example.com/", "")])
    usage = type(browsers.shutil.disk_usage(tmp_path))
    monkeypatch.setattr(browsers.shutil, "disk_usage", lambda folder: usage(10**9, 10**9, 1024))
    source = Source("Chrome", browsers.CHROMIUM, path)
    with pytest.raises(browsers.NotEnoughSpace) as caught:
        read_source(source)
    assert "not enough free disk space" in browsers.describe_read_error(source, caught.value)


def test_stale_copies_are_cleaned_but_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setattr(browsers.tempfile, "gettempdir", lambda: str(tmp_path))
    old = time.time() - 3 * 3600

    stale = tmp_path / (browsers.COPY_PREFIX + "killed")
    stale.mkdir()
    (stale / browsers.COPY_NAME).write_bytes(b"x")
    (stale / (browsers.COPY_NAME + "-wal")).write_bytes(b"x")
    os.utime(stale, (old, old))

    running = tmp_path / (browsers.COPY_PREFIX + "running")  # younger than an hour
    running.mkdir()
    (running / browsers.COPY_NAME).write_bytes(b"x")

    not_ours = tmp_path / (browsers.COPY_PREFIX + "other")  # has a file we did not make
    not_ours.mkdir()
    (not_ours / "notes.txt").write_text("keep me")
    os.utime(not_ours, (old, old))

    unrelated = tmp_path / "something-else"
    unrelated.mkdir()
    os.utime(unrelated, (old, old))

    assert browsers.clean_stale_copies() == 1
    assert not stale.exists()
    assert running.exists() and not_ours.exists() and unrelated.exists()
    assert (not_ours / "notes.txt").read_text() == "keep me"


def test_no_copy_is_left_after_a_read(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(browsers.tempfile, "tempdir", str(temp))
    path = tmp_path / "History"
    write_chromium(path, [(T0, "https://example.com/", "")])
    read_source(Source("Chrome", browsers.CHROMIUM, path))
    assert list(temp.iterdir()) == []


# ---------------------------------------------------------------------------
# 8. Only files webwrapped wrote are ever deleted
# ---------------------------------------------------------------------------

def run_demo(out, *extra):
    return cli.main(["--demo", "--year", "2025", "--no-open", "--out", str(out), *extra])


def test_files_that_are_not_ours_are_left_alone(tmp_path, capsys):
    out = tmp_path / "out"
    (out / "cards").mkdir(parents=True)
    mine = out / "cards" / "01-holiday.png"
    mine.write_bytes(b"my own picture")
    notes = out / "notes.txt"
    notes.write_text("mine")

    assert run_demo(out) == 0
    assert mine.read_bytes() == b"my own picture"
    assert notes.read_text() == "mine"
    assert "01-holiday.png" in capsys.readouterr().out  # told it was left alone

    record = json.loads((out / cli.MANIFEST).read_text())
    assert "story.html" in record["files"] and "cards/01-intro.png" in record["files"]
    assert "cards/01-holiday.png" not in record["files"]

    # A second run with fewer cards removes its own old cards and nothing else.
    assert run_demo(out, "--no-cards") == 0
    assert mine.exists() and notes.exists()
    assert not (out / "cards" / "01-intro.png").exists()
    assert (out / "story.html").exists()


def test_someone_elses_story_is_not_overwritten(tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    (out / "story.html").write_text("my novel")
    assert run_demo(out) == 1
    assert (out / "story.html").read_text() == "my novel"
    assert "webwrapped did not put there" in capsys.readouterr().err
    assert not (out / "cards").exists()


def test_a_forged_record_cannot_delete_other_files(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    keep = tmp_path / "keep.txt"
    keep.write_text("keep")
    (out / "passwords.txt").write_text("keep")
    (out / cli.MANIFEST).write_text(json.dumps(
        {"files": ["../keep.txt", "passwords.txt", str(keep), "cards/../passwords.txt"]}))
    assert run_demo(out, "--no-cards") == 0
    assert keep.read_text() == "keep"
    assert (out / "passwords.txt").read_text() == "keep"


# ---------------------------------------------------------------------------
# 9. Right-to-left text and hidden direction characters
# ---------------------------------------------------------------------------

def test_direction_controls_are_removed():
    assert clean_text("abc\u202egnp.exe") == "abcgnp.exe"
    for code in (0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067,
                 0x2068, 0x2069, 0x061C):
        assert clean_text("a" + chr(code) + "b") == "ab"


def test_direction_controls_never_reach_the_story():
    term = "moth \u202eidentification"
    visits = [v(T0 + timedelta(days=i), "https://www.google.com/search?q=" + term)
              for i in range(3)]
    stats = compute_stats(visits, year=2025, include_searches=True)
    assert "\u202e" not in json.dumps(build_slides(stats), ensure_ascii=False)


def test_hebrew_and_arabic_are_put_in_drawing_order():
    assert cards.visual_order("plain text") == "plain text"
    hebrew = "\u05e9\u05dc\u05d5\u05dd"  # shalom
    assert cards.visual_order(hebrew) == hebrew[::-1]
    # A left-to-right sentence with one Hebrew word keeps its order around it.
    assert cards.visual_order("say " + hebrew + " now") == "say " + hebrew[::-1] + " now"
    arabic = "\u0633\u0644\u0627\u0645 \u0639\u0644\u064a\u0643\u0645"  # two words
    assert cards.visual_order(arabic) == arabic[::-1]
    # Numbers inside right-to-left text still read left to right.
    assert cards.visual_order(hebrew + " 2025") == "2025 " + hebrew[::-1]
