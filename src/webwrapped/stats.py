"""Turn a list of visits into the numbers shown in the story.

The result never contains a full URL or a page title. A site is named only
when it is on the bundled list of well-known public sites (or, with
``show_all``, when it is an ordinary public site) and is not hidden. Every
other site is counted in the totals and never named.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from typing import Iterable
from urllib.parse import parse_qs, urlsplit

from .browsers import Visit
from .domains import (
    can_name,
    category_of,
    has_personal_details,
    is_sensitive,
    is_sensitive_search,
    names_any,
    normalise_search,
    registered_domain,
)

SITTING_GAP_SECONDS = 30 * 60

# "Latest night": a night run is a stretch of browsing with no gap longer than
# NIGHT_GAP that starts between 6 pm and 3 am. Only visits in such a run,
# before 5 am, count as staying up. Waking early and browsing at 4:40 am
# starts a new run after 3 am, so it does not count.
NIGHT_GAP_SECONDS = 90 * 60
NIGHT_STARTS_HOUR = 18
NIGHT_LAST_START_HOUR = 3
NIGHT_ENDS_HOUR = 5
NIGHT_MAX_SECONDS = 11 * 3600

SEARCH_REPEAT_SECONDS = 3600

# Search engines: site name start -> (path start, query parameter names)
_SEARCH_ENGINES = {
    "google": ("/search", ("q",)),
    "bing": ("/search", ("q",)),
    "duckduckgo": ("/", ("q",)),
    "yahoo": ("/search", ("p",)),
    "youtube": ("/results", ("search_query",)),
    "brave": ("/search", ("q",)),
    "ecosia": ("/search", ("q",)),
    "startpage": ("/", ("query", "q")),
    "kagi": ("/search", ("q",)),
    "yandex": ("/search", ("text",)),
    "baidu": ("/s", ("wd",)),
}

PERSONALITIES = {
    "video": ("Binge-Watcher", "One more episode is your love language."),
    "social": ("Scroller", "Your thumb has run a marathon this year."),
    "dev": ("Builder", "You spent the year making things work."),
    "news": ("News Hound", "You knew about it before the group chat did."),
    "shopping": ("Window Shopper", "Your cart is never truly empty."),
    "learning": ("Curious Mind", "You opened one article and came out an expert."),
    "work": ("Inbox Warrior", "Docs, mail, meetings, repeat."),
    "ai": ("Prompt Whisperer", "You always had a second opinion on hand."),
    "gaming": ("Player One", "Patch notes count as reading."),
    "music": ("Headphone Resident", "Your year had a soundtrack."),
    "travel": ("Daydream Traveller", "Half of your tabs were somewhere else."),
    "sports": ("Superfan", "You never missed a score."),
}
DEFAULT_PERSONALITY = ("Explorer", "Your internet does not fit in one box.")

CATEGORY_NAMES = {
    "video": "Video", "social": "Social", "dev": "Building", "news": "News",
    "shopping": "Shopping", "learning": "Learning", "work": "Work", "ai": "Assistants",
    "gaming": "Gaming", "music": "Music", "travel": "Travel", "sports": "Sports",
}


def _search_term(site: str, path: str, query: str) -> str | None:
    engine = _SEARCH_ENGINES.get(site.split(".", 1)[0])
    if not engine or not query:
        return None
    path_start, names = engine
    if not path.startswith(path_start):
        return None
    try:
        params = parse_qs(query)
    except ValueError:
        return None
    for name in names:
        if params.get(name):
            term = normalise_search(params[name][0])
            if 1 < len(term) <= 60 and "://" not in term:
                return term
    return None


# ---------------------------------------------------------------------------
# --hide
# ---------------------------------------------------------------------------

_PORT = re.compile(r":\d+$")


class HideRule:
    """One value given to --hide, in a form that can be matched against hosts.

    ``github.com`` hides that site and everything under it. A bare word such as
    ``github`` hides every host with that word as one of its parts, and every
    site whose name contains it when the word has four letters or more.
    """

    def __init__(self, raw: str):
        self.raw = raw
        text = raw.strip().lower()
        if "//" in text:
            text = text.split("//", 1)[1]
        text = text.split("/", 1)[0].split("?", 1)[0]
        if text.startswith("[") and "]" in text:
            text = text[: text.index("]") + 1]  # an IPv6 address in brackets
        else:
            text = _PORT.sub("", text)
        if text.startswith("www."):
            text = text[4:]
        self.text = text.strip(".")
        self.is_word = "." not in self.text and ":" not in self.text
        self.matched = False

    def matches(self, host: str, site: str) -> bool:
        if not self.text:
            return False
        if self.is_word:
            if self.text in host.split("."):
                return True
            return len(self.text) >= 4 and self.text in site.split(".", 1)[0]
        return host == self.text or site == self.text or host.endswith("." + self.text)

    def search_names(self) -> set[str]:
        if self.is_word:
            return {self.text}
        return {self.text, registered_domain(self.text).split(".", 1)[0]}


def parse_hide(values: Iterable[str]) -> list[HideRule]:
    rules = []
    for value in values:
        for part in value.split(","):
            if part.strip():
                rule = HideRule(part.strip())
                if rule.text:
                    rules.append(rule)
    return rules


# ---------------------------------------------------------------------------
# The main pass
# ---------------------------------------------------------------------------


def compute_stats(
    visits: Iterable[Visit],
    year: int | None = None,
    hide: Iterable[str] = (),
    use_blocklist: bool = True,
    include_searches: bool = False,
    show_all: bool = False,
) -> dict:
    """Return the stats dictionary used by the HTML story and the PNG cards."""
    rules = parse_hide(hide)
    hide_names: set[str] = set()
    for rule in rules:
        hide_names |= rule.search_names()

    # host -> (site, category, hidden by a rule or the block-list, may be named)
    host_cache: dict[str, tuple[str, str | None, bool, bool]] = {}

    total = 0
    site_counts: Counter = Counter()
    all_sites: set[str] = set()
    named_sites: set[str] = set()
    day_counts: Counter = Counter()
    hour_counts = [0] * 24
    weekday_counts = [0] * 7
    category_counts: Counter = Counter()
    browser_counts: Counter = Counter()
    search_counts: Counter = Counter()
    search_last: dict[str, float] = {}
    hidden_searches: set = set()
    page_counts: Counter = Counter()
    page_site: dict[str, str | None] = {}
    first_ts = last_ts = None

    best_sitting = None  # (pages, start, end, Counter of every site in it)
    current = None  # [pages, start, end, Counter]

    night_visits = 0
    latest_night = None  # (lateness, ts, site or None)
    run_start = run_last = None
    run_is_night = False

    def close_sitting():
        nonlocal best_sitting
        if current and (best_sitting is None or current[0] > best_sitting[0]):
            best_sitting = tuple(current)

    for visit in sorted(visits, key=lambda v: v.ts):
        try:
            parts = urlsplit(visit.url)
            hostname = parts.hostname
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or not hostname:
            continue
        when = datetime.fromtimestamp(visit.ts)
        if year is not None and when.year != year:
            continue

        host = hostname.lower()
        cached = host_cache.get(host)
        if cached is None:
            bare = host[4:] if host.startswith("www.") else host
            site = registered_domain(bare)
            category = category_of(bare, site)
            hidden = False
            for rule in rules:
                if rule.matches(bare, site):
                    rule.matched = True
                    hidden = True
            if use_blocklist and is_sensitive(category):
                hidden = True
            named = not hidden and can_name(bare, show_all)
            cached = host_cache[host] = (site, category, hidden, named)
        site, category, hidden, named = cached

        total += 1
        all_sites.add(site)
        browser_counts[visit.browser] += 1
        day_counts[when.date()] += 1
        hour_counts[when.hour] += 1
        weekday_counts[when.weekday()] += 1
        first_ts = visit.ts if first_ts is None else first_ts
        last_ts = visit.ts

        # Night runs.
        if run_last is None or visit.ts - run_last > NIGHT_GAP_SECONDS:
            run_start = visit.ts
            run_is_night = when.hour >= NIGHT_STARTS_HOUR or when.hour < NIGHT_LAST_START_HOUR
        run_last = visit.ts
        in_night_hours = when.hour >= NIGHT_STARTS_HOUR or when.hour < NIGHT_ENDS_HOUR
        if run_is_night and in_night_hours and visit.ts - run_start <= NIGHT_MAX_SECONDS:
            if when.hour < NIGHT_ENDS_HOUR:
                night_visits += 1
            lateness = ((when.hour - NIGHT_STARTS_HOUR) * 60 + when.minute) % 1440
            if latest_night is None or lateness >= latest_night[0]:
                latest_night = (lateness, visit.ts, site if named else None)

        # Sittings.
        if current is not None and visit.ts - current[2] > SITTING_GAP_SECONDS:
            close_sitting()
            current = None
        if current is None:
            current = [0, visit.ts, visit.ts, Counter()]
        current[0] += 1
        current[2] = visit.ts

        current[3][site] += 1
        if named:
            named_sites.add(site)
            site_counts[site] += 1
        if hidden:
            continue
        if category and category != "search" and not is_sensitive(category):
            category_counts[category] += 1

        term = _search_term(site, parts.path, parts.query)
        if term:
            if include_searches:
                last = search_last.get(term)
                if last is None or visit.ts - last >= SEARCH_REPEAT_SECONDS:
                    search_last[term] = visit.ts
                    if (
                        has_personal_details(term)
                        or names_any(term, hide_names, loose=True)
                        or (use_blocklist and is_sensitive_search(term))
                    ):
                        hidden_searches.add(term)
                    else:
                        search_counts[term] += 1
        elif parts.path not in ("", "/"):
            page = host + parts.path + ("?" + parts.query if parts.query else "")
            page_counts[page] += 1
            page_site[page] = site if named else None

    close_sitting()

    stats: dict = {
        "year": year,
        "total_visits": total,
        "unique_sites": len(all_sites),
        "named_site_count": len(named_sites),
        "other_site_count": len(all_sites) - len(named_sites),
        "active_days": len(day_counts),
        "browsers": [name for name, _ in browser_counts.most_common()],
        "hidden_search_count": len(hidden_searches),
        "hide_unmatched": [rule.raw for rule in rules if not rule.matched],
        "show_all": show_all,
        "top_sites": [{"site": s, "visits": n} for s, n in site_counts.most_common(10)],
        "hours": hour_counts,
        "weekdays": weekday_counts,
        "top_searches": [{"term": t, "count": n} for t, n in search_counts.most_common(8)],
        "night_visits": night_visits,
    }
    if not total:
        return stats

    stats["first_day"] = datetime.fromtimestamp(first_ts).date().isoformat()
    stats["last_day"] = datetime.fromtimestamp(last_ts).date().isoformat()

    day, day_visits = max(day_counts.items(), key=lambda item: (item[1], item[0]))
    stats["busiest_day"] = {"date": day.isoformat(), "visits": day_visits}
    peak_hour = max(range(24), key=lambda h: hour_counts[h])
    stats["busiest_hour"] = {"hour": peak_hour, "visits": hour_counts[peak_hour]}

    if latest_night is not None:
        _, night_ts, night_site = latest_night
        night_when = datetime.fromtimestamp(night_ts)
        stats["latest_night"] = {
            "time": night_when.strftime("%H:%M"),
            "date": night_when.date().isoformat(),
            "site": night_site,
        }

    pages, start, end, sitting_sites = best_sitting
    stats["rabbit_hole"] = {
        "pages": pages,
        "minutes": round((end - start) / 60),
        "date": datetime.fromtimestamp(start).date().isoformat(),
    }
    # Name the site the sitting was mostly on, but only when that site may be
    # named. A runner-up is never put in its place.
    main_site = sitting_sites.most_common(1)[0][0]
    stats["rabbit_hole"]["site"] = main_site if main_site in named_sites else None

    if page_counts:
        page, count = page_counts.most_common(1)[0]
        if count > 1:
            stats["most_rewatched"] = {"site": page_site[page], "count": count}

    stats["personality"] = _personality(category_counts, hour_counts, total)
    return stats


def _personality(category_counts: Counter, hours: list[int], total: int) -> dict:
    counted = sum(category_counts.values())
    if counted >= 20:
        top = category_counts.most_common(1)[0][0]
        name, blurb = PERSONALITIES.get(top, DEFAULT_PERSONALITY)
    else:
        name, blurb = DEFAULT_PERSONALITY
    night_share = sum(hours[0:5]) / total
    morning_share = sum(hours[5:8]) / total
    if night_share >= 0.12:
        prefix = "Midnight"
    elif morning_share >= 0.15:
        prefix = "Sunrise"
    else:
        prefix = "The"
    mix = [
        {"name": CATEGORY_NAMES.get(cat, cat.title()), "share": round(100 * n / counted)}
        for cat, n in category_counts.most_common(3)
    ] if counted else []
    return {"label": f"{prefix} {name}", "blurb": blurb, "mix": mix}
