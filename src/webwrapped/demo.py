"""Make-believe browser history, written in each browser's real database layout.

`webwrapped --demo` uses this to show the story without touching real history.
The test suite uses the same writers for its fixtures.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

from .browsers import CORE_DATA_EPOCH_OFFSET, WEBKIT_EPOCH_OFFSET

# A row is (local datetime, url, title) with an optional fourth item. When the
# fourth item is true the visit is written as background noise that a reader
# has to skip: a frame load, an embedded resource or a failed page load.
Row = Sequence

_CHROMIUM_SCHEMA = """
CREATE TABLE meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
CREATE TABLE urls(
    id INTEGER PRIMARY KEY AUTOINCREMENT, url LONGVARCHAR, title LONGVARCHAR,
    visit_count INTEGER DEFAULT 0 NOT NULL, typed_count INTEGER DEFAULT 0 NOT NULL,
    last_visit_time INTEGER NOT NULL, hidden INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE visits(
    id INTEGER PRIMARY KEY AUTOINCREMENT, url INTEGER NOT NULL, visit_time INTEGER NOT NULL,
    from_visit INTEGER, external_referrer_url TEXT, transition INTEGER DEFAULT 0 NOT NULL,
    segment_id INTEGER, visit_duration INTEGER DEFAULT 0 NOT NULL,
    incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL, opener_visit INTEGER,
    originator_cache_guid TEXT, originator_visit_id INTEGER, originator_from_visit INTEGER,
    originator_opener_visit INTEGER, is_known_to_sync BOOLEAN DEFAULT FALSE NOT NULL,
    consider_for_ntp_most_visited BOOLEAN DEFAULT FALSE NOT NULL,
    visited_link_id INTEGER DEFAULT 0 NOT NULL, app_id TEXT);
CREATE INDEX visits_url_index ON visits (url);
CREATE INDEX visits_time_index ON visits (visit_time);
"""

_FIREFOX_SCHEMA = """
CREATE TABLE moz_places(
    id INTEGER PRIMARY KEY, url LONGVARCHAR, title LONGVARCHAR, rev_host LONGVARCHAR,
    visit_count INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0 NOT NULL,
    typed INTEGER DEFAULT 0 NOT NULL, frecency INTEGER DEFAULT -1 NOT NULL,
    last_visit_date INTEGER, guid TEXT, foreign_count INTEGER DEFAULT 0 NOT NULL,
    url_hash INTEGER DEFAULT 0 NOT NULL, description TEXT, preview_image_url TEXT,
    site_name TEXT, origin_id INTEGER, recalc_frecency INTEGER NOT NULL DEFAULT 0,
    alt_frecency INTEGER, recalc_alt_frecency INTEGER NOT NULL DEFAULT 0);
CREATE TABLE moz_historyvisits(
    id INTEGER PRIMARY KEY, from_visit INTEGER, place_id INTEGER, visit_date INTEGER,
    visit_type INTEGER, session INTEGER, source INTEGER DEFAULT 0 NOT NULL,
    triggeringPlaceId INTEGER);
CREATE INDEX moz_historyvisits_dateindex ON moz_historyvisits (visit_date);
"""

_SAFARI_SCHEMA = """
CREATE TABLE history_items(
    id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL UNIQUE, domain_expansion TEXT NULL,
    visit_count INTEGER NOT NULL, daily_visit_counts BLOB NOT NULL,
    weekly_visit_counts BLOB NULL, autocomplete_triggers BLOB NULL,
    should_recompute_derived_visit_counts INTEGER NOT NULL,
    visit_count_score INTEGER NOT NULL, status_code INTEGER NOT NULL DEFAULT 0);
CREATE TABLE history_visits(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    history_item INTEGER NOT NULL REFERENCES history_items(id) ON DELETE CASCADE,
    visit_time REAL NOT NULL, title TEXT NULL, load_successful BOOLEAN NOT NULL DEFAULT 1,
    http_non_get BOOLEAN NOT NULL DEFAULT 0, synthesized BOOLEAN NOT NULL DEFAULT 0,
    redirect_source INTEGER NULL UNIQUE REFERENCES history_visits(id) ON DELETE CASCADE,
    redirect_destination INTEGER NULL UNIQUE REFERENCES history_visits(id) ON DELETE CASCADE,
    origin INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0,
    attributes INTEGER NOT NULL DEFAULT 0, score INTEGER NOT NULL DEFAULT 0);
"""

LINK_VISIT = 0x30000000  # a normal link click: chain start + chain end
FRAME_VISIT = 0x30000003  # a page loaded inside a frame


def _open_new(path: Path, schema: str) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    conn.executescript(schema)
    return conn


def _unpack(row: Row):
    when, url, title = row[0], row[1], row[2]
    noise = bool(row[3]) if len(row) > 3 else False
    return when, url, title, noise


def write_chromium(path: Path, rows: Iterable[Row]) -> None:
    """Write a Chrome, Brave, Edge or Arc ``History`` file."""
    conn = _open_new(path, _CHROMIUM_SCHEMA)
    ids: dict[str, int] = {}
    for row in rows:
        when, url, title, noise = _unpack(row)
        stamp = int((when.timestamp() + WEBKIT_EPOCH_OFFSET) * 1_000_000)
        if url not in ids:
            cursor = conn.execute(
                "INSERT INTO urls(url, title, visit_count, last_visit_time) VALUES (?,?,0,?)",
                (url, title, stamp),
            )
            ids[url] = cursor.lastrowid
        conn.execute(
            "UPDATE urls SET visit_count = visit_count + 1, last_visit_time = ? WHERE id = ?",
            (stamp, ids[url]),
        )
        conn.execute(
            "INSERT INTO visits(url, visit_time, transition) VALUES (?,?,?)",
            (ids[url], stamp, FRAME_VISIT if noise else LINK_VISIT),
        )
    conn.commit()
    conn.close()


def write_firefox(path: Path, rows: Iterable[Row]) -> None:
    """Write a Firefox ``places.sqlite`` file."""
    conn = _open_new(path, _FIREFOX_SCHEMA)
    ids: dict[str, int] = {}
    for row in rows:
        when, url, title, noise = _unpack(row)
        stamp = int(when.timestamp() * 1_000_000)
        if url not in ids:
            cursor = conn.execute(
                "INSERT INTO moz_places(url, title, visit_count, last_visit_date) VALUES (?,?,0,?)",
                (url, title, stamp),
            )
            ids[url] = cursor.lastrowid
        conn.execute(
            "UPDATE moz_places SET visit_count = visit_count + 1, last_visit_date = ? WHERE id = ?",
            (stamp, ids[url]),
        )
        conn.execute(
            "INSERT INTO moz_historyvisits(place_id, visit_date, visit_type) VALUES (?,?,?)",
            (ids[url], stamp, 4 if noise else 1),
        )
    conn.commit()
    conn.close()


def write_safari(path: Path, rows: Iterable[Row]) -> None:
    """Write a Safari ``History.db`` file."""
    conn = _open_new(path, _SAFARI_SCHEMA)
    ids: dict[str, int] = {}
    for row in rows:
        when, url, title, noise = _unpack(row)
        stamp = when.timestamp() - CORE_DATA_EPOCH_OFFSET
        if url not in ids:
            cursor = conn.execute(
                "INSERT INTO history_items(url, visit_count, daily_visit_counts, "
                "should_recompute_derived_visit_counts, visit_count_score) VALUES (?,0,?,0,0)",
                (url, b""),
            )
            ids[url] = cursor.lastrowid
        conn.execute(
            "UPDATE history_items SET visit_count = visit_count + 1 WHERE id = ?", (ids[url],)
        )
        conn.execute(
            "INSERT INTO history_visits(history_item, visit_time, title, load_successful) "
            "VALUES (?,?,?,?)",
            (ids[url], stamp, title, 0 if noise else 1),
        )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# A whole pretend year
# ---------------------------------------------------------------------------

# (site, weight, example paths)
_SITES = [
    ("www.youtube.com", 20, ["/watch?v=a1", "/watch?v=b2", "/feed/subscriptions", "/"]),
    ("github.com", 13, ["/", "/notifications", "/pulls", "/octo/hello-world"]),
    ("www.reddit.com", 11, ["/", "/r/todayilearned/", "/r/askscience/"]),
    ("en.wikipedia.org", 8, ["/wiki/Octopus", "/wiki/Roman_concrete", "/wiki/Deep_sea"]),
    ("mail.google.com", 8, ["/mail/u/0/"]),
    ("stackoverflow.com", 6, ["/questions/11227809", "/questions/231767"]),
    ("www.instagram.com", 6, ["/", "/explore/"]),
    ("www.nytimes.com", 4, ["/", "/section/science"]),
    ("www.amazon.com", 4, ["/", "/gp/cart/view.html"]),
    ("open.spotify.com", 3, ["/", "/playlist/demo"]),
    ("docs.google.com", 3, ["/document/d/demo/edit"]),
    ("www.chess.com", 2, ["/play/online", "/puzzles"]),
    ("www.chase.com", 2, ["/", "/personal/checking"]),
    ("www.webmd.com", 1, ["/sleep-disorders/default.htm"]),
    ("news.ycombinator.com", 3, ["/", "/newest"]),
    ("www.booking.com", 1, ["/searchresults.html"]),
    # Addresses that say something about the person: never named in the story.
    ("localhost:3000", 2, ["/", "/dashboard"]),
    ("wiki.corp.example.internal", 1, ["/handbook"]),
    ("janedoe.github.io", 1, ["/blog/"]),
]

_SEARCHES = [
    ("how to center a div", 9),
    ("weather tomorrow", 8),
    ("is a hot dog a sandwich", 6),
    ("best pizza near me", 5),
    ("why is the sky blue", 4),
    ("python list comprehension", 4),
    ("cheap flights to lisbon", 3),
    ("how long to boil an egg", 3),
]

# Hours of the day, weighted towards the evening.
_HOUR_WEIGHTS = [1, 1, 0, 0, 0, 0, 1, 3, 5, 7, 8, 8, 7, 7, 7, 7, 8, 9, 10, 12, 14, 13, 9, 4]

LOFI_URL = "https://www.youtube.com/watch?v=lofi-demo"


def demo_rows(year: int, last_day: date | None = None, seed: int = 7) -> list[tuple]:
    """Return a year of pretend visits as (datetime, url, title, browser) tuples."""
    rng = random.Random(seed)
    sites = [s for s in _SITES]
    site_weights = [s[1] for s in sites]
    terms = [t for t, _ in _SEARCHES]
    term_weights = [w for _, w in _SEARCHES]
    browsers = ["chrome", "chrome", "chrome", "safari", "firefox", "chrome-work"]
    end = last_day or date(year, 12, 31)
    rows: list[tuple] = []

    day = date(year, 1, 1)
    while day <= end and day.year == year:
        weekend = day.weekday() >= 5
        for _ in range(rng.randint(10, 26) + (6 if weekend else 0)):
            hour = rng.choices(range(24), weights=_HOUR_WEIGHTS)[0]
            when = datetime(day.year, day.month, day.day, hour, rng.randint(0, 59),
                            rng.randint(0, 59))
            browser = rng.choice(browsers)
            roll = rng.random()
            if roll < 0.09:
                term = rng.choices(terms, weights=term_weights)[0]
                url = "https://www.google.com/search?q=" + term.replace(" ", "+")
                rows.append((when, url, term + " - Google Search", browser))
            elif roll < 0.18:
                rows.append((when, LOFI_URL, "lofi beats to browse to", browser))
            else:
                host, _, paths = rng.choices(sites, weights=site_weights)[0]
                rows.append((when, f"https://{host}{rng.choice(paths)}", host, browser))
        day += timedelta(days=1)

    def planted(month: int, dom: int) -> bool:
        return date(year, month, dom) <= end

    # A long evening on Wikipedia: the rabbit hole.
    if planted(8, 15):
        start = datetime(year, 8, 15, 20, 5)
        for n in range(64):
            rows.append((start + timedelta(minutes=2 * n, seconds=n % 7),
                         f"https://en.wikipedia.org/wiki/Topic_{n}", f"Topic {n} - Wikipedia",
                         "chrome"))
    # One very late night.
    if planted(6, 13):
        rows.append((datetime(year, 6, 13, 3, 47, 10), "https://www.reddit.com/r/askscience/",
                     "Ask Science", "safari"))
    # One huge day, in five separate bursts.
    if planted(4, 14):
        for burst, hour in enumerate((9, 11, 14, 17, 21)):
            for n in range(30):
                host, _, paths = rng.choices(sites, weights=site_weights)[0]
                rows.append((datetime(year, 4, 14, hour, n // 2, (n * 13 + burst) % 60),
                             f"https://{host}{rng.choice(paths)}", host, "chrome"))
    rows.sort(key=lambda r: r[0])
    return rows


def build_demo_home(root: Path, year: int, last_day: date | None = None) -> Path:
    """Create a pretend macOS home folder with four browser profiles under `root`."""
    rows = demo_rows(year, last_day)

    def pick(name: str) -> list[tuple]:
        return [r[:3] for r in rows if r[3] == name]

    support = root / "Library" / "Application Support"
    write_chromium(support / "Google" / "Chrome" / "Default" / "History", pick("chrome"))
    write_chromium(support / "Google" / "Chrome" / "Profile 1" / "History", pick("chrome-work"))
    write_firefox(support / "Firefox" / "Profiles" / "demo1234.default-release" / "places.sqlite",
                  pick("firefox"))
    write_safari(root / "Library" / "Safari" / "History.db", pick("safari"))
    return root
