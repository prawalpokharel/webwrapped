"""Tests for the list of sites that may be named, searches and output files.

All data here is made up.
"""

import json
import re
from datetime import datetime, timedelta

import pytest

from webwrapped import cli
from webwrapped.browsers import Visit
from webwrapped.domains import (
    LOCAL,
    PUBLIC,
    can_name,
    category_of,
    has_personal_details,
    host_kind,
    is_sensitive,
    registered_domain,
    well_known_sites,
)
from webwrapped.slides import build_slides
from webwrapped.stats import compute_stats

T0 = datetime(2025, 3, 3, 12, 0)


def v(when, url):
    return Visit(when.timestamp(), url, "", "Chrome")


def many(url, count, start=T0):
    return [v(start + timedelta(minutes=45 * i), url) for i in range(count)]


def named_in(stats):
    return json.dumps(stats) + json.dumps(build_slides(stats))


# ---------------------------------------------------------------------------
# 1. The list of sites that may be named is short and has nothing sensitive
# ---------------------------------------------------------------------------

# Popular sites that are sensitive. None may be named by default, and
# none may be named with --show-all either.
POPULAR_BUT_SENSITIVE = [
    "mskcc.org", "psychcentral.com", "mhanational.org", "dailycaller.com", "hh.ru",
    "zippia.com", "jdsupra.com", "ielts.org", "newadvent.org", "marxists.org",
    "jpmorganchase.com", "free-daily-spins.com", "psychiatry.org", "helpguide.org",
    "unaids.org", "francetravail.fr", "zhaopin.com", "icims.com",
    "sizzling-hot-deluxe-777.com", "bookofra-play.com", "belastingdienst.nl", "nalog.ru",
    "ameli.fr", "thepiratebay.org", "pastebin.com", "legacy.com", "canada.ca",
    "state.co.us", "mega.nz", "pixiv.net", "thebump.com", "nationaldebtrelief.com",
    "bit.ly", "tinyurl.com", "t.co", "youtu.be", "irs.gov", "service.gov.uk",
]

# Words that should never be part of a name on the list. This is separate from
# the block-list in the package, so a gap in one is caught by the other.
SENSITIVE_WORDS = """
bank loan credit debt mortgage invest insur tax pay money finance fund crypto coin
health clinic hospital medic pharma doctor therap psych mental cancer drug rehab
pregnan baby fertil diet
job career recruit hiring resume salary work.day linkedin indeed glassdoor
law legal attorney court divorce
gov gouv mil nhs state senate congress parliament embassy
church bible quran islam christ catholic mosque jewish hindu faith pray
politic democrat republican conservative liberal election vote campaign party
casino poker bet gambl slots lottery bingo spins jackpot
dating tinder bumble grindr match
porn xxx sex adult nude escort hentai webcam camgirl
torrent pirate paste upload mega share.file obituar funeral legacy
visa immigra asylum refugee ielts toefl
lgbt gay lesbian queer trans
""".split()

SHORTENERS = {"bit.ly", "t.co", "goo.gl", "tinyurl.com", "youtu.be", "amzn.to", "lnkd.in",
              "ow.ly", "buff.ly", "is.gd", "g.co", "fb.me", "wa.me", "t.me", "redd.it"}


def test_the_list_is_small():
    assert 100 <= len(well_known_sites()) <= 400


@pytest.mark.parametrize("site", sorted(well_known_sites()))
def test_every_listed_site_is_safe_to_name(site):
    assert registered_domain(site) == site
    assert host_kind(site) == PUBLIC
    assert not is_sensitive(category_of(site)), category_of(site)
    assert site not in SHORTENERS
    name = site.split(".", 1)[0]
    for word in SENSITIVE_WORDS:
        assert not re.search(word, name), f"{site} has the sensitive word {word}"
    # Official and university sites are left out whatever they are.
    assert not {"gov", "edu", "ac", "mil", "gouv", "govt", "gob", "nhs"} & set(site.split("."))


@pytest.mark.parametrize("site", POPULAR_BUT_SENSITIVE)
def test_popular_sensitive_sites_are_not_listed_and_are_blocked(site):
    assert registered_domain(site) not in well_known_sites()
    assert is_sensitive(category_of(site))
    visits = many(f"https://www.{site}/page", 30) + many("https://www.wikipedia.org/", 3)
    for show_all in (False, True):
        stats = compute_stats(visits, year=2025, show_all=show_all, include_searches=True)
        assert site not in named_in(stats)
        assert [row["site"] for row in stats["top_sites"]] == ["wikipedia.org"]


def test_a_popular_site_that_is_not_listed_is_only_counted():
    # Popular and harmless-looking, and still not named: the list is opt-in.
    visits = many("https://www.some-popular-forum.com/", 50) + many("https://github.com/", 2)
    stats = compute_stats(visits, year=2025)
    assert [row["site"] for row in stats["top_sites"]] == ["github.com"]
    assert stats["other_site_count"] == 1


def test_the_list_ships_as_plain_text_with_its_rules():
    from webwrapped import domains

    text = (domains._DATA / "well_known_sites.txt").read_text(encoding="ascii")
    assert "written and checked by hand" in text
    assert not (domains._DATA / "well_known_sites.txt.gz").exists()


# ---------------------------------------------------------------------------
# 2. Router and home-network names
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("host", [
    "router.home.arpa", "x.fritz.box", "fritz.box", "nas.home", "pc.localdomain",
    "wiki.intranet", "db.private", "printer.lan", "build.corp", "abcdefgh.onion",
    "kitchen.attlocal.net", "app.localhost", "tplinkwifi.net",
])
def test_router_and_local_names_are_never_named(host):
    assert host_kind(host) == LOCAL
    assert not can_name(host, show_all=True)
    visits = many(f"http://{host}/", 20) + many("https://www.wikipedia.org/", 2)
    stats = compute_stats(visits, year=2025, show_all=True, use_blocklist=False)
    text = named_in(stats)
    assert host not in text and "fritz" not in text
    assert [row["site"] for row in stats["top_sites"]] == ["wikipedia.org"]


# ---------------------------------------------------------------------------
# 3. Searches
# ---------------------------------------------------------------------------

def search_terms(*terms, **options):
    visits = []
    for index, term in enumerate(terms):
        for repeat in range(3):
            visits.append(v(T0 + timedelta(days=index, hours=3 * repeat),
                            "https://www.google.com/search?q=" + term.replace(" ", "+")))
    stats = compute_stats(visits, year=2025, include_searches=True, **options)
    return [row["term"] for row in stats["top_searches"]], stats


@pytest.mark.parametrize("hide", ["github", "github.com", "https://github.com/"])
def test_hide_covers_every_part_of_an_address_in_a_search(hide):
    shown, _ = search_terms("gist.github.com raw", "github actions cache",
                            "raw.githubusercontent.com file", "how to center a div",
                            hide=[hide])
    assert shown == ["how to center a div"]


@pytest.mark.parametrize("term", [
    "linkedin jane doe",
    "glassdoor acme salaries",
    "jira.corp.acme.internal outage",
    "janedoe.github.io theme",
    "pin 4821 reset",
    "wifi password change",
    "verification code not arriving",
    "average salary designer",
    "flight ba 2490 status",
    "192.168.1.1 admin",
    "localhost refused to connect",
    "smalltown-bakery-example.com opening hours",
    "router.home.arpa setup",
])
def test_personal_searches_are_left_out(term):
    shown, stats = search_terms(term, "how to center a div")
    assert shown == ["how to center a div"]
    assert stats["hidden_search_count"] == 1
    # These do not depend on the block-list being on.
    if has_personal_details(term):
        shown, _ = search_terms(term, "how to center a div", use_blocklist=False)
        assert shown == ["how to center a div"]


@pytest.mark.parametrize("term", [
    "how to center a div", "python 3.12 release notes", "node.js tutorial",
    "github.com actions", "wikipedia.org octopus", "weather tomorrow",
])
def test_ordinary_searches_are_kept(term):
    shown, _ = search_terms(term)
    assert shown == [term]


def test_searches_warning_is_printed(tmp_path, capsys):
    out = tmp_path / "o"
    cli.main(["--demo", "--year", "2025", "--no-open", "--no-cards", "--out", str(out),
              "--searches"])
    printed = capsys.readouterr().out
    assert "Searches can contain names" in printed
    cli.main(["--demo", "--year", "2025", "--no-open", "--no-cards", "--out", str(out)])
    assert "Searches can contain names" not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 4. A file is replaced only when it is still the one webwrapped wrote
# ---------------------------------------------------------------------------

def run_demo(out, *extra):
    return cli.main(["--demo", "--year", "2025", "--no-open", "--out", str(out), *extra])


def test_a_swapped_file_is_not_replaced(tmp_path, capsys):
    out = tmp_path / "out"
    assert run_demo(out) == 0
    card = out / "cards" / "01-intro.png"
    assert card.exists()
    card.write_bytes(b"my own picture, saved over the card")
    (out / "story.html").write_text("my own page")

    assert run_demo(out) == 1
    message = capsys.readouterr().err
    assert "cards/01-intro.png" in message and "story.html" in message
    assert card.read_bytes() == b"my own picture, saved over the card"
    assert (out / "story.html").read_text() == "my own page"
    # Its untouched cards were its own, so those were cleared.
    assert not (out / "cards" / "02-top-sites.png").exists()


def test_the_record_has_a_checksum_for_each_file(tmp_path):
    out = tmp_path / "out"
    assert run_demo(out) == 0
    record = json.loads((out / cli.MANIFEST).read_text())["files"]
    assert set(record) >= {"story.html", "cards/01-intro.png"}
    assert record["story.html"] == cli._checksum(out / "story.html")
    assert run_demo(out) == 0  # a second run replaces its own files without complaint


def test_a_record_without_checksums_deletes_nothing(tmp_path):
    out = tmp_path / "out"
    (out / "cards").mkdir(parents=True)
    card = out / "cards" / "01-intro.png"
    card.write_bytes(b"mine")
    (out / cli.MANIFEST).write_text(json.dumps({"files": ["cards/01-intro.png"]}))
    assert run_demo(out) == 1
    assert card.read_bytes() == b"mine"
    (out / cli.MANIFEST).write_text(json.dumps({"files": {"cards/01-intro.png": "0" * 64}}))
    assert run_demo(out) == 1
    assert card.read_bytes() == b"mine"


# ---------------------------------------------------------------------------
# Searches that point at a person, an account or a machine
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("term", [
    "janedoe.tumblr.com",
    "acmecorp.slack.com standup",
    "en.wikipedia.org octopus",
    "10.0.0.5",
    "10.0.0.5:8080 dashboard",
    "[fe80::1]",
    "fe80::1 ping",
    "x.com/janedoe",
    "github.com/janedoe/dotfiles",
    "facebook john smith",
    "instagram jane doe",
    "jane doe twitter",
    "tiktok maria garcia lopez",
    "reddit u throwaway janedoe",
    "x john smith",
])
def test_searches_for_people_accounts_and_machines_are_left_out(term):
    assert has_personal_details(term)
    shown, stats = search_terms(term, "how to center a div", use_blocklist=False)
    assert shown == ["how to center a div"]
    assert stats["hidden_search_count"] == 1


@pytest.mark.parametrize("term", [
    "reddit dark mode", "how to delete facebook messages", "tiktok trending songs",
    "github actions cache",
    "www.wikipedia.org octopus", "m.youtube.com", "youtube lofi beats", "x ray",
    "meeting at 12:30", "python 3.12 release notes",
])
def test_ordinary_searches_near_those_rules_are_kept(term):
    assert not has_personal_details(term)


@pytest.mark.parametrize("site", ["dropbox.com", "box.com", "telegram.org", "plex.tv"])
def test_file_hosts_and_private_messengers_are_not_listed(site):
    assert site not in well_known_sites()


# ---------------------------------------------------------------------------
# The longest sitting never names a runner-up
# ---------------------------------------------------------------------------

def sitting(urls):
    return [v(T0 + timedelta(seconds=20 * i), url) for i, url in enumerate(urls)]


def hole_line(stats):
    slide = next(s for s in build_slides(stats) if s["key"] == "rabbit-hole")
    return slide["lines"][-1]


def test_sitting_on_a_private_host_is_not_credited_to_a_listed_site():
    visits = sitting(["http://192.168.1.1/admin"] * 60 + ["https://bandcamp.com/discover"] * 10)
    for show_all in (False, True):
        stats = compute_stats(visits, year=2025, show_all=show_all)
        assert stats["rabbit_hole"]["pages"] == 70
        assert stats["rabbit_hole"]["site"] is None
        assert hole_line(stats) == "mostly on one other site"
        assert "192.168" not in named_in(stats)


def test_sitting_on_a_sensitive_or_unlisted_site_is_not_credited_either():
    for url in ("https://www.webmd.com/a", "https://smalltown-bakery-example.com/menu"):
        stats = compute_stats(sitting([url] * 30 + ["https://github.com/x"] * 5), year=2025)
        assert hole_line(stats) == "mostly on one other site"


def test_sitting_on_a_listed_site_names_it():
    visits = sitting(["https://bandcamp.com/discover"] * 30 + ["http://192.168.1.1/"] * 5)
    stats = compute_stats(visits, year=2025)
    assert stats["rabbit_hole"]["site"] == "bandcamp.com"
    assert hole_line(stats) == "mostly on bandcamp.com"


def test_show_all_warning_says_sensitive_sites_will_be_named(tmp_path, capsys):
    cli.main(["--demo", "--year", "2025", "--no-open", "--no-cards", "--show-all",
              "--out", str(tmp_path / "o")])
    printed = capsys.readouterr().out
    assert "WILL name sensitive" in printed and "block-list does not know" in printed
