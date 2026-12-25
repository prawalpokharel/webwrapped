import re
import socket
from datetime import datetime

import pytest
from PIL import Image

from webwrapped import cli
from webwrapped.demo import write_chromium, write_safari


@pytest.fixture
def no_network(monkeypatch):
    """Fail the test if anything tries to open a network connection."""

    def refuse(*args, **kwargs):
        raise AssertionError("webwrapped tried to use the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def test_demo_makes_story_and_cards_without_network(tmp_path, no_network, capsys):
    out = tmp_path / "out"
    code = cli.main(["--demo", "--year", "2025", "--no-open", "--searches", "--out", str(out)])
    assert code == 0

    html = (out / "story.html").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in html and "default-src 'none'" in html
    # Nothing in the page points anywhere: no links, no remote assets.
    assert not re.search(r"https?://|//[a-z]|src=|href=|url\(|@import|fetch\(|XMLHttpRequest", html)
    assert "youtube.com" in html and "wikipedia.org" in html
    assert "chase" not in html and "webmd" not in html

    cards = sorted((out / "cards").glob("*.png"))
    assert len(cards) == 9
    assert cards[0].name == "01-intro.png"
    for card in cards:
        with Image.open(card) as image:
            assert image.size == (1080, 1920)
            assert image.format == "PNG"
            assert len(image.resize((27, 48)).getcolors(maxcolors=5000)) > 20  # not a blank image

    printed = capsys.readouterr().out
    assert "Nothing is uploaded" in printed
    assert "counted but never named" in printed
    assert "story.html" in printed


def test_hide_and_no_cards(tmp_path):
    out = tmp_path / "out"
    code = cli.main(["--demo", "--year", "2025", "--no-open", "--no-cards", "--out", str(out),
                     "--hide", "youtube.com", "--hide", "github.com,reddit.com"])
    assert code == 0
    html = (out / "story.html").read_text(encoding="utf-8")
    for hidden in ("youtube", "github", "reddit"):
        assert hidden not in html
    assert not (out / "cards").exists()


def _fake_home(tmp_path, monkeypatch, rows_by_browser):
    home = tmp_path / "home"
    support = home / "Library" / "Application Support"
    if "chrome" in rows_by_browser:
        write_chromium(support / "Google" / "Chrome" / "Default" / "History",
                       rows_by_browser["chrome"])
    if "safari" in rows_by_browser:
        write_safari(home / "Library" / "Safari" / "History.db", rows_by_browser["safari"])
    real = cli.find_sources
    monkeypatch.setattr(cli, "find_sources", lambda: real("darwin", home, {}))
    monkeypatch.chdir(tmp_path)
    return home


def test_real_run_reads_fixture_profiles(tmp_path, monkeypatch, capsys):
    this_year = datetime.now().year
    rows = [(datetime(this_year, 1, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(5)]
    _fake_home(tmp_path, monkeypatch, {"chrome": rows, "safari": rows[:2]})
    assert cli.main(["--no-open", "--no-cards"]) == 0
    printed = capsys.readouterr().out
    assert "Chrome (Default)" in printed and "Safari" in printed
    assert "Read 7 page visits" in printed
    assert (tmp_path / f"webwrapped-{this_year}" / "story.html").is_file()


def test_browser_filter(tmp_path, monkeypatch, capsys):
    this_year = datetime.now().year
    rows = [(datetime(this_year, 1, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(5)]
    _fake_home(tmp_path, monkeypatch, {"chrome": rows, "safari": rows[:2]})
    assert cli.main(["--no-open", "--no-cards", "--browser", "Safari"]) == 0
    assert "Read 2 page visits" in capsys.readouterr().out


def test_falls_back_to_latest_year_with_history(tmp_path, monkeypatch, capsys):
    rows = [(datetime(2019, 5, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(3)]
    _fake_home(tmp_path, monkeypatch, {"chrome": rows})
    assert cli.main(["--no-open", "--no-cards"]) == 0
    assert "using 2019 instead" in capsys.readouterr().out
    assert (tmp_path / "webwrapped-2019" / "story.html").is_file()


def test_empty_year_suggests_years_that_have_history(tmp_path, monkeypatch, capsys):
    rows = [(datetime(2019, 5, 2, 10, n), f"https://example.com/p{n}", "P") for n in range(3)]
    _fake_home(tmp_path, monkeypatch, {"chrome": rows})
    assert cli.main(["--no-open", "--year", "2021"]) == 1
    error = capsys.readouterr().err
    assert "No browsing history was found for 2021" in error
    assert "webwrapped --year 2019" in error
    assert "Traceback" not in error


def test_no_browsers_message(tmp_path, monkeypatch, capsys):
    _fake_home(tmp_path, monkeypatch, {})
    assert cli.main(["--no-open"]) == 1
    error = capsys.readouterr().err
    assert "No browser history was found" in error and "--demo" in error


@pytest.mark.parametrize(
    "args, expected",
    [
        (["--year", "twenty"], "is not a year"),
        (["--year", "1800"], "no browsing history for 1800"),
        (["--browser", "netscape"], "not a browser webwrapped knows"),
    ],
)
def test_friendly_errors_for_bad_input(args, expected, capsys):
    assert cli.main(args + ["--no-open"]) == 1
    error = capsys.readouterr().err
    assert expected in error and "Traceback" not in error


def test_unwritable_output_folder(tmp_path, capsys):
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    code = cli.main(["--demo", "--year", "2025", "--no-open", "--out", str(blocker / "sub")])
    assert code == 1
    assert "could not be saved" in capsys.readouterr().err


def test_cards_render_without_any_system_font(tmp_path, monkeypatch):
    """A computer with none of the known fonts still gets readable cards."""
    from webwrapped import cards

    monkeypatch.setattr(cards, "_font_path", lambda bold: None)
    monkeypatch.setattr(cards, "_fallback_paths", lambda: ())
    monkeypatch.setattr(cards, "_emoji_font", lambda: (None, 0))
    cards._char_font.cache_clear()
    try:
        out = tmp_path / "out"
        assert cli.main(["--demo", "--year", "2025", "--no-open", "--out", str(out)]) == 0
        files = sorted((out / "cards").glob("*.png"))
        assert len(files) == 8
        with Image.open(files[1]) as image:
            assert image.size == (1080, 1920)
            assert len(image.resize((27, 48)).getcolors(maxcolors=5000)) > 20
    finally:
        cards._char_font.cache_clear()
