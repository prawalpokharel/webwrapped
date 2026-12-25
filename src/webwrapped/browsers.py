"""Find browser history databases and read visits from them.

Each database is copied to a temporary folder before it is opened, because a
running browser locks the original. The copy is deleted as soon as it is read.

What counts as a visit, as far as each browser records it:

- a page that finished loading in a tab on this computer;
- not a page inside a frame, not a download, not a reload;
- not the middle hops of a redirect, only the page that was reached;
- not a visit copied in from another device by Chrome sync or iCloud.

Firefox does not mark which visits came from Firefox Sync, so those cannot be
told apart and are counted.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Mapping, NamedTuple, Optional

# Seconds between 1601-01-01 (Chrome/WebKit epoch) and 1970-01-01 (Unix epoch).
WEBKIT_EPOCH_OFFSET = 11_644_473_600
# Seconds between 1970-01-01 and 2001-01-01 (Apple Core Data epoch).
CORE_DATA_EPOCH_OFFSET = 978_307_200

CHROMIUM = "chromium"
FIREFOX = "firefox"
SAFARI = "safari"

COPY_PREFIX = "webwrapped-copy-"
COPY_NAME = "history.sqlite"
BIG_FILE_BYTES = 50 * 1024 * 1024
PROGRESS_EVERY = 100_000


class Visit(NamedTuple):
    ts: float  # Unix seconds
    url: str
    title: str  # always empty: page titles are not read
    browser: str


class VisitList(list):
    """The visits from one file. `damaged` is true when the file broke off part-way."""

    damaged = False


@dataclass(frozen=True)
class Source:
    browser: str  # display name, e.g. "Chrome"
    kind: str  # chromium, firefox or safari
    path: Path
    profile: str = ""


@dataclass
class Problem:
    """Something that stopped one browser from being read, in plain English."""

    browser: str
    message: str


class NotEnoughSpace(OSError):
    """The temporary folder has no room for a copy of the history file."""


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def _chromium_roots(platform: str, home: Path, env: Mapping[str, str]) -> list[tuple[str, Path]]:
    if platform == "darwin":
        base = home / "Library" / "Application Support"
        return [
            ("Chrome", base / "Google" / "Chrome"),
            ("Brave", base / "BraveSoftware" / "Brave-Browser"),
            ("Edge", base / "Microsoft Edge"),
            ("Arc", base / "Arc" / "User Data"),
        ]
    if platform.startswith("win"):
        local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return [
            ("Chrome", local / "Google" / "Chrome" / "User Data"),
            ("Edge", local / "Microsoft" / "Edge" / "User Data"),
            ("Brave", local / "BraveSoftware" / "Brave-Browser" / "User Data"),
        ]
    config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    return [
        ("Chrome", config / "google-chrome"),
        ("Edge", config / "microsoft-edge"),
        ("Brave", config / "BraveSoftware" / "Brave-Browser"),
        ("Chromium", config / "chromium"),
    ]


def _firefox_roots(platform: str, home: Path, env: Mapping[str, str]) -> list[Path]:
    if platform == "darwin":
        return [home / "Library" / "Application Support" / "Firefox" / "Profiles"]
    if platform.startswith("win"):
        roaming = Path(env.get("APPDATA") or home / "AppData" / "Roaming")
        return [roaming / "Mozilla" / "Firefox" / "Profiles"]
    return [
        home / ".mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
        home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox",
    ]


def _safe_dirs(root: Path) -> list[Path]:
    try:
        return sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return []


def safari_blocked_message(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    app = {
        "Apple_Terminal": "Terminal",
        "iTerm.app": "iTerm",
        "vscode": "Visual Studio Code",
        "WarpTerminal": "Warp",
        "ghostty": "Ghostty",
    }.get(env.get("TERM_PROGRAM", ""), "your terminal app")
    return (
        "macOS is keeping Safari's history private from " + app + ". To include Safari:\n"
        "      1. Open System Settings > Privacy & Security > Full Disk Access.\n"
        "      2. Switch on " + app + " (use the + button if it is not in the list).\n"
        "      3. Quit " + app + " completely, open it again and run webwrapped once more.\n"
        "    Your other browsers were still read. To skip this note, pick browsers\n"
        "    yourself, for example: webwrapped --browser chrome"
    )


def find_sources(
    platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[list[Source], list[Problem]]:
    """Return every history database found, plus browsers that are blocked."""
    platform = sys.platform if platform is None else platform
    home = Path.home() if home is None else Path(home)
    env = os.environ if env is None else env
    sources: list[Source] = []
    problems: list[Problem] = []

    for name, root in _chromium_roots(platform, home, env):
        for profile in _safe_dirs(root):
            if profile.name == "Default" or profile.name.startswith("Profile "):
                history = profile / "History"
                if history.is_file():
                    sources.append(Source(name, CHROMIUM, history, profile.name))

    for root in _firefox_roots(platform, home, env):
        for profile in _safe_dirs(root):
            places = profile / "places.sqlite"
            if places.is_file():
                sources.append(Source("Firefox", FIREFOX, places, profile.name))

    if platform == "darwin":
        safari = home / "Library" / "Safari"
        if safari.is_dir():
            try:
                os.listdir(safari)
            except PermissionError:
                problems.append(Problem("Safari", safari_blocked_message(env)))
            else:
                candidates = [safari / "History.db"]
                profile_roots = [
                    safari / "Profiles",
                    home / "Library" / "Containers" / "com.apple.Safari" / "Data"
                    / "Library" / "Safari" / "Profiles",
                ]
                for profile_root in profile_roots:
                    candidates += [p / "History.db" for p in _safe_dirs(profile_root)]
                for candidate in candidates:
                    if candidate.is_file():
                        label = "" if candidate.parent == safari else candidate.parent.name
                        sources.append(Source("Safari", SAFARI, candidate, label))

    return sources, problems


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _has_table(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def _year_bounds(year: int | None) -> tuple[float, float] | None:
    if year is None:
        return None
    return datetime(year, 1, 1).timestamp(), datetime(year + 1, 1, 1).timestamp()


EARLIEST_VISIT = 788_918_400  # 1995-01-01, before any of these browsers existed


def _visit(seconds, url, browser: str):
    """Build a Visit, or return None for a row that is damaged or not a web page."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return None
    if not EARLIEST_VISIT <= seconds <= time.time() + 172_800:
        return None
    if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")):
        return None
    return Visit(seconds, url, "", browser)


def _bad_time(when) -> bool:
    return not isinstance(when, (int, float)) or when <= 0  # unset or damaged


def _read_chromium(conn: sqlite3.Connection, bounds, browser: str) -> Iterator[Visit]:
    where = []
    params: list = []
    if bounds:
        where.append("v.visit_time >= ? AND v.visit_time < ?")
        params = [int((b + WEBKIT_EPOCH_OFFSET) * 1_000_000) for b in bounds]
    # Visits that arrived through Chrome sync were made on another device.
    if "originator_cache_guid" in _columns(conn, "visits"):
        where.append("(v.originator_cache_guid IS NULL OR v.originator_cache_guid = '')")
    if _has_table(conn, "visit_source"):
        # visit_source lists visits that were not browsed here: 0 is synced,
        # 2 to 5 are imports and extensions. Locally browsed visits have no row.
        where.append("v.id NOT IN (SELECT id FROM visit_source WHERE source != 1)")
    sql = "SELECT v.visit_time, u.url, v.transition FROM visits v JOIN urls u ON u.id = v.url"
    if where:
        sql += " WHERE " + " AND ".join(where)
    for when, url, transition in conn.execute(sql, params):
        if _bad_time(when):
            continue
        transition = transition if isinstance(transition, int) else 0
        if transition & 0xFF in (3, 4, 8):  # pages inside frames, and reloads
            continue
        # Skip the middle hops of a redirect chain. Only the last hop is a page
        # the person saw.
        if transition & 0xFFFFFF00 and not transition & 0x20000000:
            continue
        visit = _visit(when / 1_000_000 - WEBKIT_EPOCH_OFFSET, url, browser)
        if visit:
            yield visit


def _read_firefox(conn: sqlite3.Connection, bounds, browser: str) -> Iterator[Visit]:
    # A visit that another visit was redirected from is a hop, not a page seen.
    where = [
        "v.id NOT IN (SELECT from_visit FROM moz_historyvisits "
        "WHERE visit_type IN (5, 6) AND from_visit IS NOT NULL)"
    ]
    params: list = []
    if bounds:
        where.append("v.visit_date >= ? AND v.visit_date < ?")
        params = [int(b * 1_000_000) for b in bounds]
    sql = (
        "SELECT v.visit_date, p.url, v.visit_type "
        "FROM moz_historyvisits v JOIN moz_places p ON p.id = v.place_id"
        " WHERE " + " AND ".join(where)
    )
    for when, url, visit_type in conn.execute(sql, params):
        if _bad_time(when):
            continue
        if visit_type in (4, 7, 8, 9):  # embedded content, downloads, frames, reloads
            continue
        visit = _visit(when / 1_000_000, url, browser)
        if visit:
            yield visit


def _read_safari(conn: sqlite3.Connection, bounds, browser: str) -> Iterator[Visit]:
    columns = _columns(conn, "history_visits")
    where = []
    params: list = []
    if "redirect_destination" in columns:
        where.append("v.redirect_destination IS NULL")
    if "load_successful" in columns:
        where.append("v.load_successful IS NOT 0")
    if "origin" in columns:
        where.append("(v.origin = 0 OR v.origin IS NULL)")  # 1 means synced by iCloud
    if bounds:
        where.append("v.visit_time >= ? AND v.visit_time < ?")
        params = [b - CORE_DATA_EPOCH_OFFSET for b in bounds]
    sql = (
        "SELECT v.visit_time, i.url "
        "FROM history_visits v JOIN history_items i ON i.id = v.history_item"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)
    for when, url in conn.execute(sql, params):
        if _bad_time(when):
            continue
        visit = _visit(when + CORE_DATA_EPOCH_OFFSET, url, browser)
        if visit:
            yield visit


_READERS = {CHROMIUM: _read_chromium, FIREFOX: _read_firefox, SAFARI: _read_safari}


def clean_stale_copies(older_than_seconds: float = 3600) -> int:
    """Delete temporary copies left behind by a run that was killed.

    Only folders that webwrapped names and that hold nothing but its own copy
    files are removed, and only when they are older than an hour, so a run
    that is still going is left alone.
    """
    removed = 0
    try:
        candidates = list(Path(tempfile.gettempdir()).glob(COPY_PREFIX + "*"))
    except OSError:
        return 0
    allowed = {COPY_NAME, COPY_NAME + "-wal", COPY_NAME + "-shm", COPY_NAME + "-journal"}
    for folder in candidates:
        try:
            if not folder.is_dir() or folder.is_symlink():
                continue
            if time.time() - folder.stat().st_mtime < older_than_seconds:
                continue
            names = {p.name for p in folder.iterdir()}
            if not names <= allowed:
                continue
            for name in names:
                (folder / name).unlink()
            folder.rmdir()
            removed += 1
        except OSError:
            continue
    return removed


def _copy_database(source: Path, folder: Path) -> Path:
    size = source.stat().st_size
    free = shutil.disk_usage(folder).free
    if free < size + 20 * 1024 * 1024:
        raise NotEnoughSpace(
            f"needs {size // 1_000_000:,} MB free for a temporary copy, "
            f"only {free // 1_000_000:,} MB available"
        )
    target = folder / COPY_NAME
    shutil.copyfile(source, target)
    # Write-ahead-log files have the newest visits. A rollback journal
    # ("-journal") is left behind on purpose, since applying it would undo
    # changes.
    for suffix in ("-wal", "-shm"):
        side = source.with_name(source.name + suffix)
        if side.is_file():
            try:
                shutil.copyfile(side, target.with_name(target.name + suffix))
            except OSError:
                pass
    return target


Progress = Optional[Callable[[str, int], None]]


def read_source(source: Source, year: int | None = None, progress: Progress = None) -> VisitList:
    """Copy one history database to a temp folder and return its visits.

    Raises PermissionError when the operating system blocks the copy and
    sqlite3.Error when nothing in the file can be read. When the file is
    damaged part-way through, the visits read before the damage are returned
    with ``damaged`` set.

    `progress`, when given, is called with ("copy", size in bytes) before a
    large file is copied and ("rows", count) every 100,000 visits.
    """
    bounds = _year_bounds(year)
    reader = _READERS[source.kind]
    size = source.path.stat().st_size
    if progress and size >= BIG_FILE_BYTES:
        progress("copy", size)
    with tempfile.TemporaryDirectory(prefix=COPY_PREFIX) as tmp:
        copy = _copy_database(source.path, Path(tmp))
        try:
            return _read_copy(copy, reader, bounds, source.browser, progress)
        except sqlite3.DatabaseError:
            # A half-written log file can make the copy unreadable. Try once
            # more with the main file alone.
            removed = False
            for suffix in ("-wal", "-shm"):
                side = copy.with_name(copy.name + suffix)
                if side.exists():
                    side.unlink()
                    removed = True
            if not removed:
                raise
            return _read_copy(copy, reader, bounds, source.browser, progress)


def _read_copy(copy: Path, reader, bounds, browser: str, progress: Progress) -> VisitList:
    conn = sqlite3.connect(str(copy))
    visits = VisitList()
    try:
        for visit in reader(conn, bounds, browser):
            visits.append(visit)
            if progress and len(visits) % PROGRESS_EVERY == 0:
                progress("rows", len(visits))
    except sqlite3.DatabaseError:
        if not visits:
            raise
        visits.damaged = True  # keep what was read before the damaged part
    finally:
        conn.close()
    return visits


def describe_read_error(source: Source, error: Exception) -> str:
    """Turn a failure to read one browser into a sentence a non-coder can act on."""
    if isinstance(error, NotEnoughSpace):
        return (
            f"There is not enough free disk space to read the {source.browser} history "
            f"({error}). Free some space and run webwrapped again."
        )
    if isinstance(error, PermissionError):
        if source.kind == SAFARI:
            return safari_blocked_message()
        return (
            f"The computer would not let webwrapped copy the {source.browser} history file. "
            f"Close {source.browser} completely and run webwrapped again."
        )
    if isinstance(error, sqlite3.Error):
        return (
            f"The {source.browser} history file could not be read. It is damaged, or it is "
            "not a history file webwrapped understands. It was skipped."
        )
    return f"The {source.browser} history file could not be opened ({error}). It was skipped."
