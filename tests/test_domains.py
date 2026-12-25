import pytest

from webwrapped.domains import (
    category_of,
    is_sensitive,
    is_sensitive_search,
    registered_domain,
)


@pytest.mark.parametrize(
    "host, expected",
    [
        ("www.youtube.com", "youtube.com"),
        ("m.news.bbc.co.uk", "bbc.co.uk"),
        ("example.com", "example.com"),
        ("EN.Wikipedia.org.", "wikipedia.org"),
        ("shop.example.com.au", "example.com.au"),
        ("someone.github.io", "someone.github.io"),
        ("localhost", "localhost"),
        ("192.168.1.10", "192.168.1.10"),
    ],
)
def test_registered_domain(host, expected):
    assert registered_domain(host) == expected


def test_categories_prefer_the_full_host():
    assert category_of("mail.google.com") == "work"
    assert category_of("www.google.com") == "search"
    assert category_of("www.google.co.uk") == "search"
    assert category_of("music.youtube.com") == "music"
    assert category_of("www.youtube.com") == "video"
    assert category_of("totally-unknown-site.example") is None


@pytest.mark.parametrize(
    "host",
    ["www.pornhub.com", "www.chase.com", "www.webmd.com", "my.smalltownbank.com",
     "riverside-clinic.org", "tinder.com", "luckycasino.net"],
)
def test_sensitive_sites_are_flagged(host):
    assert is_sensitive(category_of(host))


def test_ordinary_sites_are_not_sensitive():
    for host in ("github.com", "www.nytimes.com", "essex.ac.uk", "example.org"):
        assert not is_sensitive(category_of(host))


def test_sensitive_searches():
    assert is_sensitive_search("flu symptoms in adults")
    assert is_sensitive_search("best bank account")
    assert not is_sensitive_search("python syntax error")
    assert not is_sensitive_search("university of essex")
    assert not is_sensitive_search("how to center a div")
