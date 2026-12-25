"""Tests for privacy filters and awkward inputs. All data here is made up."""

import sqlite3
from datetime import datetime, timedelta

import pytest
from PIL import Image

from webwrapped import browsers, cards, cli
from webwrapped.browsers import Source, Visit, read_source
from webwrapped.demo import write_chromium, write_firefox, write_safari
from webwrapped.domains import (
    _CATEGORY_BY_DOMAIN,
    SENSITIVE_CATEGORIES,
    category_of,
    has_personal_details,
    is_sensitive,
    is_sensitive_search,
    registered_domain,
)
from webwrapped.slides import FOOTER, build_slides, fmt_minutes
from webwrapped.stats import compute_stats

T0 = datetime(2025, 3, 3, 12, 0)


def v(when, url, title=""):
    return Visit(when.timestamp(), url, title, "Chrome")


def searches(*terms, **options):
    visits = []
    for index, term in enumerate(terms):
        for repeat in range(2):
            visits.append(v(T0 + timedelta(days=index, hours=2 * repeat),
                            "https://www.google.com/search?q=" + term.replace(" ", "+")))
    options.setdefault("include_searches", True)
    stats = compute_stats(visits, year=2025, **options)
    return [row["term"] for row in stats["top_searches"]], stats


# ---- 1. old cards must not survive a rerun --------------------------------


def _demo(out, *extra):
    assert cli.main(["--demo", "--year", "2025", "--no-open", "--out", str(out), *extra]) == 0
    folder = out / "cards"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def test_rerun_removes_cards_from_the_earlier_run(tmp_path):
    out = tmp_path / "out"
    first = _demo(out, "--searches")
    assert "06-searches.png" in first and len(first) == 9
    (out / "cards" / "my-own-notes.txt").write_text("keep me")
    (out / "holiday.png").write_bytes(b"not ours")

    second = _demo(out)
    assert not any("searches" in name for name in second)
    assert second == [
        "01-intro.png", "02-top-sites.png", "03-rhythm.png", "04-night.png",
        "05-rabbit-hole.png", "06-replay.png", "07-personality.png", "08-recap.png",
        "my-own-notes.txt",
    ]
    assert "kept asking" not in (out / "story.html").read_text(encoding="utf-8")
    assert (out / "holiday.png").read_bytes() == b"not ours"

    third = _demo(out, "--no-cards")
    assert third == ["my-own-notes.txt"]


def test_rerun_with_hide_leaves_no_trace_of_the_hidden_site(tmp_path):
    out = tmp_path / "out"
    _demo(out, "--no-cards")
    assert "wikipedia.org" in (out / "story.html").read_text(encoding="utf-8")
    _demo(out, "--no-cards", "--hide", "wikipedia.org")
    assert "wikipedia" not in (out / "story.html").read_text(encoding="utf-8")


# ---- 2 and 11. registered domains and subdomains of sensitive sites ----------


@pytest.mark.parametrize(
    "host, expected",
    [
        ("foo.gouv.fr", "foo.gouv.fr"),
        ("www.foo.gouv.fr", "foo.gouv.fr"),
        ("foo.qld.gov.au", "foo.qld.gov.au"),
        ("foo.ne.kr", "foo.ne.kr"),
        ("111.nhs.uk", "111.nhs.uk"),
        ("www.city.kawasaki.jp", "city.kawasaki.jp"),
        ("a.b.example.ck", "b.example.ck"),
        ("www.ck", "www.ck"),
        ("shop.example.com.np", "example.com.np"),
        ("deep.sub.example.co.uk", "example.co.uk"),
    ],
)
def test_registered_domain_uses_the_public_suffix_list(host, expected):
    assert registered_domain(host) == expected


def test_nhs_subdomains_are_hidden():
    for host in ("111.nhs.uk", "www.nhs.uk", "some-surgery.nhs.uk", "a.b.nhs.uk"):
        assert category_of(host) == "health"
    visits = [v(T0 + timedelta(minutes=n), "https://111.nhs.uk/page") for n in range(5)]
    stats = compute_stats(visits, year=2025)
    assert stats["top_sites"] == [] and stats["other_site_count"] == 1


def test_every_sensitive_table_entry_also_covers_its_subdomains():
    for name, category in _CATEGORY_BY_DOMAIN.items():
        if category in SENSITIVE_CATEGORIES:
            assert category_of(name) == category, name
            assert is_sensitive(category_of("some.part." + name)), name


# ---- 3. broader lists, brand-aware searches, fewer false positives ----------


@pytest.mark.parametrize(
    "host",
    ["barclays.com", "www.halifax.co.uk", "americanexpress.co.uk", "paytm.com",
     "esewa.com.np", "brazzers.com", "www.tube8.com", "ladbrokes.com", "paddypower.com",
     "badoo.com", "ashleymadison.com", "online.barclays.de", "chase.co.uk"],
)
def test_more_sensitive_sites_are_hidden(host):
    assert is_sensitive(category_of(host))


def test_bundled_list_holds_thousands_of_sites_and_no_mainstream_ones():
    from webwrapped.domains import _sensitive_lists

    bundled = _sensitive_lists()
    assert len(bundled) > 20_000
    assert set(bundled.values()) == {"adult", "gambling"}
    for mainstream in ("reddit.com", "tumblr.com", "youtube.com", "wikipedia.org",
                       "github.com", "imgur.com", "blogspot.com", "wordpress.com"):
        assert mainstream not in bundled
        assert not is_sensitive(category_of(mainstream))


@pytest.mark.parametrize(
    "term",
    ["chase login", "webmd headache", "std test near me", "viagra price", "miscarriage",
     "xanax", "Barclays app", "is pornhub.com down", "paddypower offer"],
)
def test_sensitive_searches_are_hidden(term):
    assert is_sensitive_search(term)
    shown, stats = searches(term, "weather tomorrow")
    assert shown == ["weather tomorrow"]
    assert stats["hidden_search_count"] == 1


@pytest.mark.parametrize(
    "term",
    ["taxi near me", "pillow fort", "rashford goals", "python syntax error",
     "university of essex", "who won the game", "how to center a div"],
)
def test_harmless_searches_are_not_hidden(term):
    assert not is_sensitive_search(term)
    shown, _ = searches(term)
    assert shown == [term]


def test_searches_slide_is_off_unless_asked_for(tmp_path):
    visits = [v(T0 + timedelta(hours=n), "https://www.google.com/search?q=train+times")
              for n in range(3)]
    visits += [v(T0 + timedelta(hours=n, minutes=5), "https://example.com/a") for n in range(3)]
    keys = [s["key"] for s in build_slides(compute_stats(visits, year=2025))]
    assert "searches" not in keys
    keys = [s["key"] for s in build_slides(compute_stats(visits, year=2025,
                                                         include_searches=True))]
    assert "searches" in keys


# ---- 4. --hide also covers searches -----------------------------------------


def test_hide_removes_searches_that_name_the_site():
    shown, stats = searches("github actions cache", "GitHub.com status", "train times",
                            hide=["github.com"])
    assert shown == ["train times"]
    assert stats["hidden_search_count"] == 2
    shown, _ = searches("github actions cache", "train times")
    assert "github actions cache" in shown


# ---- 12. personal details in searches ---------------------------------------


@pytest.mark.parametrize(
    "term",
    ["jane.doe@example.net inbox", "jane.doe＠example.net inbox", "call 415 555 0134",
     "+44 20 7946 0958", "order 123456 status", "parcel 90210"],
)
def test_searches_with_personal_details_are_dropped(term):
    assert has_personal_details(term)
    shown, stats = searches(term, "train times", use_blocklist=False)
    assert shown == ["train times"]
    assert stats["hidden_search_count"] == 1


def test_ordinary_numbers_in_searches_are_kept():
    for term in ("iphone 15 review", "top 10 films", "24 hour pharmacy sign", "python 3.12"):
        assert not has_personal_details(term)
    # Four digits in a row could be a PIN or a flight, so those are left out.
    assert has_personal_details("best phone 2025")


# ---- 5. cards draw non-Latin text and emoji ----------------------------------


def test_missing_characters_are_detected():
    main = cards._font_path(True)
    assert cards._has_glyph(main, "A")
    assert not cards._has_glyph(main, "￿")


def test_non_latin_text_switches_to_a_font_that_has_it():
    main = cards._font_path(True)
    chars = [c for c in "日नп한" if not cards._has_glyph(main, c)]
    covered = [c for c in chars if any(cards._has_glyph(p, c) for p in cards._fallback_paths())]
    if not covered:
        pytest.skip("this computer has no fallback font for the test characters")
    for char in covered:
        (font, chunk), = cards._runs(char, True)
        assert font != main and chunk == char
        assert cards.text_width(char, 58) > 0


def test_card_with_mixed_scripts_and_emoji_renders():
    slide = {
        "key": "searches", "eyebrow": "Web Wrapped 2025", "title": "You kept asking",
        "big": "", "unit": "", "lines": [], "hours": None, "peak": None, "footer": FOOTER,
        "items": [
            {"label": "नमस्ते 日本語", "value": "3",
             "frac": 1.0},
            {"label": "pizza \U0001f355 \U0001f468‍\U0001f469‍\U0001f467 café",
             "value": "2", "frac": 0.5},
        ],
    }
    image = cards.render_card(slide)
    assert image.size == (1080, 1920)
    assert [chunk for font, chunk in cards._runs("a\U0001f355️b", True)
            if font == "emoji"] in ([], ["\U0001f355"])


# ---- 6. only an unreadable history file ---------------------------------------


def _home_with(tmp_path, monkeypatch, files):
    home = tmp_path / "home"
    support = home / "Library" / "Application Support"
    paths = {
        "chrome": support / "Google" / "Chrome" / "Default" / "History",
        "firefox": support / "Firefox" / "Profiles" / "x.default" / "places.sqlite",
        "safari": home / "Library" / "Safari" / "History.db",
    }
    writers = {"chrome": write_chromium, "firefox": write_firefox, "safari": write_safari}
    for name, rows in files.items():
        if rows == "corrupt":
            paths[name].parent.mkdir(parents=True, exist_ok=True)
            paths[name].write_text("this is not a database " * 200)
        else:
            writers[name](paths[name], rows)
    real = cli.find_sources
    monkeypatch.setattr(cli, "find_sources", lambda **kw: real("darwin", home, {}))
    monkeypatch.chdir(tmp_path)
    return home, paths


def test_only_a_corrupt_file_says_it_could_not_be_read(tmp_path, monkeypatch, capsys):
    _home_with(tmp_path, monkeypatch, {"chrome": "corrupt"})
    assert cli.main(["--no-open"]) == 1
    captured = capsys.readouterr()
    assert "None of the browser history files could be read" in captured.err
    assert "Chrome" in captured.err
    assert "had no page visits" not in captured.err + captured.out
    assert "Traceback" not in captured.err


def test_a_corrupt_file_beside_a_good_one_is_skipped(tmp_path, monkeypatch, capsys):
    year = datetime.now().year
    rows = [(datetime(year, 1, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(4)]
    _home_with(tmp_path, monkeypatch, {"chrome": "corrupt", "firefox": rows})
    assert cli.main(["--no-open", "--no-cards"]) == 0
    printed = capsys.readouterr().out
    assert "Read 4 page visits" in printed and "Note about Chrome" in printed


# ---- 9. counts agree, singular words, zero-minute sittings --------------------


def test_per_browser_counts_add_up_to_the_total(tmp_path, monkeypatch, capsys):
    year = datetime.now().year
    rows = [(datetime(year, 1, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(5)]
    rows += [
        (datetime(year, 1, 2, 11, 0), "chrome://settings/", "Settings"),
        (datetime(year, 1, 2, 11, 1), "file:///tmp/notes.txt", "Notes"),
        (datetime(year, 1, 2, 11, 2), "about:blank", ""),
    ]
    one = [(datetime(year, 1, 3, 9, 0), "https://example.org/only", "Only")]
    _home_with(tmp_path, monkeypatch, {"chrome": rows, "safari": one})
    assert cli.main(["--no-open", "--no-cards"]) == 0
    printed = capsys.readouterr().out
    lines = [ln for ln in printed.splitlines() if ln.rstrip().endswith(("visits", "visit"))
             and ln.startswith("  ")]
    assert sum(int(ln.split()[-2].replace(",", "")) for ln in lines) == 6
    assert "Read 6 page visits across 2 sites." in printed
    assert any(ln.rstrip().endswith(" 1 visit") for ln in lines)
    assert "1 visits" not in printed


def test_singular_words_for_a_single_site(tmp_path, monkeypatch, capsys):
    year = datetime.now().year
    one = [(datetime(year, 1, 3, 9, 0), "https://example.org/only", "Only")]
    _home_with(tmp_path, monkeypatch, {"safari": one})
    assert cli.main(["--no-open", "--no-cards"]) == 0
    assert "Read 1 page visit across 1 site." in capsys.readouterr().out


def test_a_sitting_shorter_than_a_minute_is_not_called_one_minute():
    visits = [v(T0, "https://a.example/1"), v(T0 + timedelta(seconds=5), "https://a.example/2")]
    stats = compute_stats(visits, year=2025)
    assert stats["rabbit_hole"]["minutes"] == 0
    assert fmt_minutes(0) == "under a minute"
    hole = next(s for s in build_slides(stats) if s["key"] == "rabbit-hole")
    assert "1 min" not in " ".join(hole["lines"])
    assert "within a minute" in " ".join(hole["lines"])


# ---- 10. damaged rows are skipped, not the whole file --------------------------


GOOD = [
    (datetime(2025, 5, 1, 10, 0), "https://example.com/a", "A"),
    (datetime(2025, 5, 1, 10, 5), "https://example.com/b", "B"),
    (datetime(2025, 5, 1, 10, 9), "https://example.com/c", "C"),
]


def _loose_database(path, kind):
    """A history file whose time column accepts anything, as a damaged one would."""
    conn = sqlite3.connect(str(path))
    if kind == "chromium":
        conn.executescript(
            "CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT);"
            "CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER, visit_time, "
            "transition INTEGER);"
        )
    else:
        conn.executescript(
            "CREATE TABLE history_items(id INTEGER PRIMARY KEY, url TEXT);"
            "CREATE TABLE history_visits(id INTEGER PRIMARY KEY, history_item INTEGER, "
            "visit_time, title TEXT);"
        )
    for number, (when, url, title) in enumerate(GOOD, start=1):
        if kind == "chromium":
            stamp = int((when.timestamp() + browsers.WEBKIT_EPOCH_OFFSET) * 1_000_000)
            conn.execute("INSERT INTO urls VALUES (?,?,?)", (number, url, title))
            conn.execute("INSERT INTO visits(url, visit_time, transition) VALUES (?,?,805306368)",
                         (number, stamp))
        else:
            stamp = when.timestamp() - browsers.CORE_DATA_EPOCH_OFFSET
            conn.execute("INSERT INTO history_items VALUES (?,?)", (number, url))
            conn.execute("INSERT INTO history_visits(history_item, visit_time, title) "
                         "VALUES (?,?,?)", (number, stamp, title))
    conn.commit()
    conn.close()


@pytest.mark.parametrize("kind", ["chromium", "firefox", "safari"])
def test_rows_with_missing_or_zero_times_are_skipped(kind, tmp_path):
    path = tmp_path / "db"
    if kind == "chromium":
        _loose_database(path, kind)
        insert = "INSERT INTO visits(url, visit_time, transition) VALUES (1, ?, 805306368)"
    elif kind == "firefox":
        write_firefox(path, GOOD)
        insert = "INSERT INTO moz_historyvisits(place_id, visit_date, visit_type) VALUES (1, ?, 1)"
    else:
        _loose_database(path, kind)
        insert = "INSERT INTO history_visits(history_item, visit_time) VALUES (1, ?)"
    conn = sqlite3.connect(str(path))
    for bad in (None, 0, "not a time", -5, 9_000_000_000_000_000_000):
        conn.execute(insert, (bad,))
    conn.commit()
    conn.close()

    source = Source("Test", kind, path)
    everything = read_source(source, None)
    assert len(everything) == 3
    assert all(datetime.fromtimestamp(x.ts).year == 2025 for x in everything)
    assert len(read_source(source, 2025)) == 3
    stats = compute_stats(everything, year=None)
    assert stats["first_day"] == "2025-05-01" and stats["total_visits"] == 3


def test_rows_with_missing_addresses_are_skipped(tmp_path):
    path = tmp_path / "places.sqlite"
    write_firefox(path, GOOD)
    conn = sqlite3.connect(str(path))
    conn.execute("INSERT INTO moz_places(id, url, title) VALUES (50, NULL, NULL)")
    stamp = int(datetime(2025, 5, 2, 9, 0).timestamp() * 1_000_000)
    conn.execute("INSERT INTO moz_historyvisits(place_id, visit_date, visit_type) VALUES (50,?,1)",
                 (stamp,))
    conn.commit()
    conn.close()
    assert len(read_source(Source("Firefox", browsers.FIREFOX, path), 2025)) == 3


# ---- --home ---------------------------------------------------------------------


def test_home_option_reads_a_chosen_folder(tmp_path, monkeypatch, capsys):
    year = datetime.now().year
    rows = [(datetime(year, 2, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(3)]
    other = tmp_path / "backup-home"
    if cli.sys.platform == "darwin":
        target = other / "Library" / "Application Support" / "Google" / "Chrome" / "Default"
    elif cli.sys.platform.startswith("win"):
        target = other / "AppData" / "Local" / "Google" / "Chrome" / "User Data" / "Default"
    else:
        target = other / ".config" / "google-chrome" / "Default"
    write_chromium(target / "History", rows)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["--no-open", "--no-cards", "--home", str(other)]) == 0
    assert "Read 3 page visits" in capsys.readouterr().out

    assert cli.main(["--no-open", "--home", str(tmp_path / "missing")]) == 1
    assert "does not exist" in capsys.readouterr().err


def test_story_cards_are_real_pngs_after_a_rerun(tmp_path):
    out = tmp_path / "out"
    _demo(out)
    names = _demo(out)
    assert len(names) == 8
    with Image.open(out / "cards" / names[0]) as image:
        assert image.size == (1080, 1920)
