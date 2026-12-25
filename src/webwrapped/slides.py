"""Lay the stats out as a list of slides.

The HTML story and the PNG cards are both drawn from this one list, so they
always show the same thing.
"""

from __future__ import annotations

from datetime import date

FOOTER = "Made on my laptop. Nothing was uploaded."

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def fmt_count(n: int) -> str:
    return f"{n:,}"


def fmt_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{_WEEKDAYS[d.weekday()]} {d.day} {_MONTHS[d.month - 1]}"


def fmt_hour(hour: int) -> str:
    return f"{hour % 12 or 12} {'am' if hour < 12 else 'pm'}"


def fmt_time(hhmm: str) -> str:
    hour, minute = (int(x) for x in hhmm.split(":"))
    return f"{hour % 12 or 12}:{minute:02d} {'am' if hour < 12 else 'pm'}"


def fmt_minutes(minutes: int) -> str:
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def _plural(n: int, word: str) -> str:
    return f"{fmt_count(n)} {word}{'' if n == 1 else 's'}"


# Invisible characters that change the direction text is drawn in. A search
# could use them to disguise what it says.
_DIRECTION_CONTROLS = dict.fromkeys(
    [0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)]
)


def clean_text(text: str) -> str:
    """Remove direction-control and other invisible control characters."""
    text = text.translate(_DIRECTION_CONTROLS)
    return "".join(ch for ch in text if ch == " " or ch.isprintable())


def _others_note(stats: dict, shown: int) -> str:
    others = stats["unique_sites"] - shown
    if others <= 0:
        return ""
    return f"and {_plural(others, 'other site')}"


def build_slides(stats: dict) -> list[dict]:
    """Return the slides for a stats dictionary. Slides with no data are left out."""
    year = stats.get("year")
    label = str(year) if year else "All time"
    eyebrow = f"Web Wrapped {label}" if year else "Web Wrapped"
    slides: list[dict] = []

    def add(key, title, big="", unit="", lines=(), items=(), hours=None, peak=None, note=""):
        slides.append({
            "key": key, "eyebrow": eyebrow, "title": clean_text(title), "big": clean_text(big),
            "unit": unit, "lines": [clean_text(line) for line in lines if line],
            "items": [dict(item, label=clean_text(item["label"])) for item in items],
            "hours": hours, "peak": peak, "note": note, "footer": FOOTER,
        })

    browsers = stats.get("browsers") or []
    add(
        "intro",
        f"Your {label} on the internet" if year else "Your time on the internet",
        fmt_count(stats["total_visits"]),
        "pages opened",
        [
            f"across {_plural(stats['unique_sites'], 'site')} on "
            f"{_plural(stats['active_days'], 'different day')}",
            ("Read from " + ", ".join(browsers)) if browsers else "",
        ],
    )

    top = stats.get("top_sites") or []
    if top:
        most = top[0]["visits"]
        add(
            "top-sites",
            "Your top sites",
            items=[
                {"label": row["site"], "value": fmt_count(row["visits"]),
                 "frac": row["visits"] / most}
                for row in top[:5]
            ],
            note=_others_note(stats, len(top[:5])),
        )

    busiest = stats.get("busiest_day")
    if busiest:
        peak = stats["busiest_hour"]["hour"]
        add(
            "rhythm",
            "Your busiest day",
            fmt_date(busiest["date"]),
            lines=[
                f"{_plural(busiest['visits'], 'page')} in a single day",
                f"Your peak hour all year: {fmt_hour(peak)}",
            ],
            hours=stats["hours"],
            peak=peak,
        )

    night = stats.get("latest_night")
    if night:
        where = f", still on {night['site']}" if night.get("site") else ""
        nights = stats.get("night_visits", 0)
        add(
            "night",
            "Your latest night",
            fmt_time(night["time"]),
            lines=[
                f"{fmt_date(night['date'])}{where}",
                f"{_plural(nights, 'page')} opened after midnight before bed"
                if nights else "You were in bed before midnight all year",
            ],
        )

    hole = stats.get("rabbit_hole")
    if hole and hole["pages"] > 1:
        add(
            "rabbit-hole",
            "Your longest rabbit hole",
            fmt_count(hole["pages"]),
            "pages in one sitting",
            [
                f"{fmt_minutes(hole['minutes'])} without a break on {fmt_date(hole['date'])}"
                if hole["minutes"] >= 1 else f"all within a minute on {fmt_date(hole['date'])}",
                f"mostly on {hole['site']}" if hole.get("site") else "mostly on one other site",
            ],
        )

    searches = stats.get("top_searches") or []
    if searches:
        most = searches[0]["count"]
        add(
            "searches",
            "You kept asking",
            items=[
                {"label": row["term"], "value": fmt_count(row["count"]),
                 "frac": row["count"] / most}
                for row in searches[:5]
            ],
        )

    again = stats.get("most_rewatched")
    if again:
        add(
            "replay",
            "Your most revisited page",
            fmt_count(again["count"]),
            "visits to one page",
            [f"on {again['site']}" if again.get("site") else "on a site kept private"],
        )

    who = stats.get("personality")
    if who:
        add(
            "personality",
            "Your internet personality",
            who["label"],
            lines=[who["blurb"]],
            items=[
                {"label": row["name"], "value": f"{row['share']}%", "frac": row["share"] / 100}
                for row in who["mix"]
            ],
        )

    if top and who:
        recap = [
            {"label": "Pages opened", "value": fmt_count(stats["total_visits"]), "frac": None},
            {"label": "Top site", "value": top[0]["site"], "frac": None},
            {"label": "Peak hour", "value": fmt_hour(stats["busiest_hour"]["hour"]), "frac": None},
        ]
        if night:
            recap.append({"label": "Latest night", "value": fmt_time(night["time"]),
                          "frac": None})
        recap.append({"label": "Longest sitting", "value": _plural(hole["pages"], "page"),
                      "frac": None})
        add("recap", f"My {label} online" if year else "My time online", who["label"], items=recap)

    return slides
