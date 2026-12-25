import json
from datetime import datetime, timedelta

from webwrapped.browsers import Visit
from webwrapped.slides import build_slides
from webwrapped.stats import compute_stats


def v(when, url, title="", browser="Chrome"):
    return Visit(when.timestamp(), url, title, browser)


def sample():
    visits = []
    # An ordinary afternoon: 3 visits to example.com on 10 Feb.
    for minute in (0, 5, 10):
        visits.append(v(datetime(2025, 2, 10, 15, minute), "https://www.example.com/"))
    # A rabbit hole: 12 wiki pages, one a minute, on 2 Mar from 20:00.
    for n in range(12):
        visits.append(v(datetime(2025, 3, 2, 20, n),
                        f"https://en.wikipedia.org/wiki/Page_{n}"))
    # A very late night on 5 May.
    visits.append(v(datetime(2025, 5, 5, 3, 47), "https://www.reddit.com/r/space/"))
    # One page opened again and again, an hour apart.
    for n in range(6):
        visits.append(v(datetime(2025, 6, 1, 8) + timedelta(hours=n),
                        "https://videos.example.org/watch?id=42#t=10", "(3) Cat video"))
    # Searches. The same search twice within the hour counts once.
    visits.append(v(datetime(2025, 6, 2, 10, 0), "https://www.google.com/search?q=Sourdough+Starter"))
    visits.append(v(datetime(2025, 6, 2, 10, 1),
                    "https://www.google.com/search?q=sourdough+starter&start=10"))
    visits.append(v(datetime(2025, 6, 3, 10, 0), "https://duckduckgo.com/?q=sourdough+starter"))
    visits.append(v(datetime(2025, 6, 3, 11, 0), "https://www.bing.com/search?q=train+times"))
    visits.append(v(datetime(2025, 6, 3, 12, 0), "https://www.google.com/search?q=rash+on+arm"))
    # Sensitive sites.
    visits.append(v(datetime(2025, 6, 4, 9, 0), "https://www.chase.com/personal/login?token=SECRET"))
    visits.append(v(datetime(2025, 6, 4, 9, 30), "https://www.pornhub.com/view?x=1"))
    visits.append(v(datetime(2025, 6, 4, 10, 0), "https://www.webmd.com/a-z/condition"))
    # Things that are not web pages, and another year.
    visits.append(v(datetime(2025, 6, 5, 9, 0), "chrome://settings/"))
    visits.append(v(datetime(2025, 6, 5, 9, 0), "file:///Users/someone/secret.pdf"))
    visits.append(v(datetime(2024, 6, 5, 9, 0), "https://www.example.com/old"))
    return visits


def test_totals_and_top_sites():
    stats = compute_stats(sample(), year=2025)
    assert stats["total_visits"] == 3 + 12 + 1 + 6 + 5 + 3
    assert stats["top_sites"][0] == {"site": "wikipedia.org", "visits": 12}
    assert "example.org" not in json.dumps(stats)  # not on the well-known list
    shown = compute_stats(sample(), year=2025, show_all=True)
    assert {"site": "example.org", "visits": 6} in shown["top_sites"]
    assert stats["browsers"] == ["Chrome"]
    assert stats["first_day"] == "2025-02-10"


def test_busiest_day_and_hour():
    stats = compute_stats(sample(), year=2025)
    assert stats["busiest_day"] == {"date": "2025-03-02", "visits": 12}
    assert stats["busiest_hour"] == {"hour": 20, "visits": 12}
    assert sum(stats["hours"]) == stats["total_visits"]


def late_night():
    """An evening that runs on, with no long break, until 3:47 am."""
    times = [datetime(2025, 5, 4, 23, 30), datetime(2025, 5, 5, 0, 45),
             datetime(2025, 5, 5, 2, 0), datetime(2025, 5, 5, 3, 10),
             datetime(2025, 5, 5, 3, 47)]
    return [v(when, "https://www.reddit.com/r/space/") for when in times]


def test_latest_night():
    stats = compute_stats(sample() + late_night(), year=2025)
    assert stats["latest_night"] == {"time": "03:47", "date": "2025-05-05", "site": "reddit.com"}
    assert stats["night_visits"] == 5  # four from that night, and sample()'s own 3:47 am


def test_an_early_riser_is_not_a_late_night():
    # sample() has one lone visit at 3:47 am with nothing before it that night.
    stats = compute_stats(sample(), year=2025)
    assert stats["latest_night"]["time"] == "20:11"  # the end of the evening rabbit hole
    assert stats["night_visits"] == 0
    riser = [v(datetime(2025, 7, 1, 22, 0), "https://example.com/a"),
             v(datetime(2025, 7, 2, 4, 40), "https://example.com/b"),
             v(datetime(2025, 7, 2, 4, 55), "https://example.com/c")]
    stats = compute_stats(riser, year=2025)
    assert stats["latest_night"]["time"] == "22:00"
    assert stats["night_visits"] == 0


def test_rabbit_hole_is_the_longest_sitting():
    hole = compute_stats(sample(), year=2025)["rabbit_hole"]
    assert hole == {"pages": 12, "minutes": 11, "date": "2025-03-02", "site": "wikipedia.org"}


def test_top_searches_are_merged_and_cleaned():
    assert compute_stats(sample(), year=2025)["top_searches"] == []  # off unless asked for
    stats = compute_stats(sample(), year=2025, include_searches=True)
    assert stats["top_searches"][0] == {"term": "sourdough starter", "count": 2}
    assert {"term": "train times", "count": 1} in stats["top_searches"]
    assert all("rash" not in row["term"] for row in stats["top_searches"])
    assert stats["hidden_search_count"] == 1


def test_most_rewatched_shows_domain_and_count_only():
    stats = compute_stats(sample(), year=2025)
    assert stats["most_rewatched"] == {"site": None, "count": 6}
    stats = compute_stats(sample(), year=2025, show_all=True)
    assert stats["most_rewatched"] == {"site": "example.org", "count": 6}
    assert "Cat video" not in json.dumps(stats)  # page titles are never read


def test_sensitive_sites_are_counted_but_never_named():
    stats = compute_stats(sample(), year=2025)
    text = json.dumps(stats)
    for name in ("chase", "pornhub", "webmd"):
        assert name not in text
    assert stats["other_site_count"] >= 3
    shown = compute_stats(sample(), year=2025, use_blocklist=False)
    assert "chase.com" not in json.dumps(shown)  # still not a well-known safe site
    shown = compute_stats(sample(), year=2025, use_blocklist=False, show_all=True)
    assert "chase.com" in json.dumps(shown)


def test_hide_removes_a_site_everywhere():
    stats = compute_stats(sample(), year=2025, hide=["Wikipedia.org", "https://www.reddit.com/"])
    text = json.dumps(stats)
    assert "wikipedia" not in text and "reddit" not in text
    assert stats["rabbit_hole"]["pages"] == 12 and stats["rabbit_hole"]["site"] is None
    assert stats["latest_night"]["site"] is None
    assert stats["total_visits"] == 30


def test_year_filter():
    assert compute_stats(sample(), year=2024)["total_visits"] == 1
    assert compute_stats(sample(), year=None)["total_visits"] == 31
    assert compute_stats(sample(), year=2023)["total_visits"] == 0


def test_no_full_urls_anywhere_in_stats_or_slides():
    stats = compute_stats(sample(), year=2025, show_all=True, use_blocklist=False,
                          include_searches=True)
    slides = build_slides(stats)
    text = json.dumps([stats, slides])
    for fragment in ("://", "/wiki/", "watch?id", "SECRET", "token=", "/personal"):
        assert fragment not in text
    assert [s["key"] for s in slides] == [
        "intro", "top-sites", "rhythm", "night", "rabbit-hole", "searches", "replay",
        "personality", "recap",
    ]


def test_personality_follows_the_biggest_category():
    visits = [v(datetime(2025, 1, 1, 12) + timedelta(days=n), "https://github.com/x/y")
              for n in range(30)]
    visits += [v(datetime(2025, 3, 1, 12) + timedelta(days=n), "https://www.youtube.com/watch")
               for n in range(10)]
    who = compute_stats(visits, year=2025)["personality"]
    assert who["label"] == "The Builder"
    assert who["mix"][0] == {"name": "Building", "share": 75}

    night = [v(datetime(2025, 1, 1, 1) + timedelta(days=n), "https://www.youtube.com/watch")
             for n in range(30)]
    assert compute_stats(night, year=2025)["personality"]["label"] == "Midnight Binge-Watcher"

    few = [v(datetime(2025, 1, 1, 12), "https://unknown.example/")]
    assert compute_stats(few, year=2025)["personality"]["label"] == "The Explorer"
