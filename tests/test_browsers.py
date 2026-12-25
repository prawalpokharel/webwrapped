import hashlib
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from webwrapped import browsers
from webwrapped.browsers import Source, describe_read_error, find_sources, read_source
from webwrapped.demo import write_chromium, write_firefox, write_safari

WRITERS = {
    browsers.CHROMIUM: write_chromium,
    browsers.FIREFOX: write_firefox,
    browsers.SAFARI: write_safari,
}

ROWS = [
    (datetime(2025, 2, 3, 9, 15, 0), "https://example.com/a", "Page A"),
    (datetime(2025, 2, 3, 23, 59, 30), "https://example.com/a", "Page A"),
    (datetime(2025, 7, 20, 14, 0, 5), "https://news.example.org/story", "Story"),
    (datetime(2025, 7, 20, 14, 0, 6), "https://ads.example.net/frame", "Ad", True),  # noise
    (datetime(2024, 12, 31, 23, 59, 59), "https://old.example.com/", "Last year"),
    (datetime(2026, 1, 1, 0, 0, 1), "https://new.example.com/", "Next year"),
]


@pytest.fixture(params=sorted(WRITERS))
def source(request, tmp_path):
    path = tmp_path / "profile" / "history-file"
    WRITERS[request.param](path, ROWS)
    return Source("Test", request.param, path)


def test_reads_one_year_with_correct_timestamps(source):
    visits = read_source(source, 2025)
    assert len(visits) == 3
    got = sorted(datetime.fromtimestamp(v.ts).replace(microsecond=0) for v in visits)
    assert got == [ROWS[0][0], ROWS[1][0], ROWS[2][0]]
    assert {v.url for v in visits} == {"https://example.com/a", "https://news.example.org/story"}
    assert all(v.browser == "Test" for v in visits)


def test_reads_all_years_and_skips_noise(source):
    visits = read_source(source, None)
    assert len(visits) == 5
    assert not any("ads.example.net" in v.url for v in visits)


def test_original_file_is_never_modified(source):
    before = hashlib.sha256(source.path.read_bytes()).hexdigest()
    listing = sorted(os.listdir(source.path.parent))
    read_source(source, 2025)
    assert hashlib.sha256(source.path.read_bytes()).hexdigest() == before
    assert sorted(os.listdir(source.path.parent)) == listing


def test_reads_while_the_browser_holds_a_lock(source):
    lock = sqlite3.connect(str(source.path))
    lock.execute("BEGIN EXCLUSIVE")
    try:
        assert len(read_source(source, 2025)) == 3
    finally:
        lock.rollback()
        lock.close()


def test_reads_recent_visits_from_the_write_ahead_log(tmp_path):
    path = tmp_path / "places.sqlite"
    write_firefox(path, ROWS[:1])
    writer = sqlite3.connect(str(path))
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute(
        "INSERT INTO moz_places(id, url, title) VALUES (99, 'https://fresh.example.com/', 'Fresh')"
    )
    stamp = int(datetime(2025, 3, 1, 12, 0).timestamp() * 1_000_000)
    writer.execute(
        "INSERT INTO moz_historyvisits(place_id, visit_date, visit_type) VALUES (99, ?, 1)",
        (stamp,),
    )
    writer.commit()
    try:
        assert Path(str(path) + "-wal").stat().st_size > 0
        visits = read_source(Source("Firefox", browsers.FIREFOX, path), 2025)
    finally:
        writer.close()
    assert {v.url for v in visits} == {"https://example.com/a", "https://fresh.example.com/"}


def test_a_file_that_is_not_a_database_gives_a_plain_message(tmp_path):
    path = tmp_path / "History"
    path.write_text("this is not a database, it is a text file " * 50)
    source = Source("Chrome", browsers.CHROMIUM, path)
    with pytest.raises(sqlite3.Error) as caught:
        read_source(source, 2025)
    message = describe_read_error(source, caught.value)
    assert "Chrome" in message and "skipped" in message


def _touch_history(path: Path, kind: str):
    WRITERS[kind](path, ROWS[:1])


def test_finds_every_browser_on_macos(tmp_path):
    support = tmp_path / "Library" / "Application Support"
    _touch_history(support / "Google" / "Chrome" / "Default" / "History", browsers.CHROMIUM)
    _touch_history(support / "Google" / "Chrome" / "Profile 2" / "History", browsers.CHROMIUM)
    _touch_history(support / "BraveSoftware" / "Brave-Browser" / "Default" / "History",
                   browsers.CHROMIUM)
    _touch_history(support / "Microsoft Edge" / "Default" / "History", browsers.CHROMIUM)
    _touch_history(support / "Arc" / "User Data" / "Default" / "History", browsers.CHROMIUM)
    _touch_history(support / "Firefox" / "Profiles" / "abc.default" / "places.sqlite",
                   browsers.FIREFOX)
    _touch_history(tmp_path / "Library" / "Safari" / "History.db", browsers.SAFARI)
    (support / "Google" / "Chrome" / "System Profile").mkdir()

    sources, problems = find_sources("darwin", tmp_path, {})
    assert problems == []
    names = sorted((s.browser, s.profile) for s in sources)
    assert names == [
        ("Arc", "Default"), ("Brave", "Default"), ("Chrome", "Default"),
        ("Chrome", "Profile 2"), ("Edge", "Default"), ("Firefox", "abc.default"),
        ("Safari", ""),
    ]
    for found in sources:
        assert len(read_source(found, 2025)) == 1


def test_finds_browsers_on_windows(tmp_path):
    local = tmp_path / "AppData" / "Local"
    roaming = tmp_path / "AppData" / "Roaming"
    _touch_history(local / "Google" / "Chrome" / "User Data" / "Default" / "History",
                   browsers.CHROMIUM)
    _touch_history(local / "Microsoft" / "Edge" / "User Data" / "Profile 1" / "History",
                   browsers.CHROMIUM)
    _touch_history(roaming / "Mozilla" / "Firefox" / "Profiles" / "x.default" / "places.sqlite",
                   browsers.FIREFOX)
    env = {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}
    sources, _ = find_sources("win32", tmp_path, env)
    assert sorted(s.browser for s in sources) == ["Chrome", "Edge", "Firefox"]


def test_finds_browsers_on_linux(tmp_path):
    _touch_history(tmp_path / ".config" / "google-chrome" / "Default" / "History",
                   browsers.CHROMIUM)
    _touch_history(tmp_path / ".config" / "microsoft-edge" / "Default" / "History",
                   browsers.CHROMIUM)
    _touch_history(tmp_path / ".mozilla" / "firefox" / "x.default" / "places.sqlite",
                   browsers.FIREFOX)
    sources, _ = find_sources("linux", tmp_path, {})
    assert sorted(s.browser for s in sources) == ["Chrome", "Edge", "Firefox"]


def test_no_browsers_is_an_empty_list(tmp_path):
    assert find_sources("darwin", tmp_path, {}) == ([], [])


def test_safari_without_full_disk_access_explains_the_fix(tmp_path, monkeypatch):
    safari = tmp_path / "Library" / "Safari"
    _touch_history(safari / "History.db", browsers.SAFARI)
    real_listdir = os.listdir

    def blocked(path="."):
        if Path(path) == safari:
            raise PermissionError(1, "Operation not permitted")
        return real_listdir(path)

    monkeypatch.setattr(browsers.os, "listdir", blocked)
    sources, problems = find_sources("darwin", tmp_path, {"TERM_PROGRAM": "Apple_Terminal"})
    assert sources == []
    assert len(problems) == 1 and problems[0].browser == "Safari"
    message = problems[0].message
    assert "Full Disk Access" in message
    assert "System Settings" in message
    assert "Terminal" in message


def test_safari_permission_error_while_copying(tmp_path):
    source = Source("Safari", browsers.SAFARI, tmp_path / "History.db")
    message = describe_read_error(source, PermissionError(1, "Operation not permitted"))
    assert "Full Disk Access" in message
