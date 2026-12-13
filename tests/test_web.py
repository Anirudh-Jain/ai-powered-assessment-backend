import socket

import httpx2
import pytest

from src.services import web


@pytest.fixture
def internet(monkeypatch):
    """Fake name lookups and responses. Records the requests that were sent."""

    class Internet:
        def __init__(self):
            self.addresses = {"example.com": ["93.184.216.34"]}
            self.pages: dict[str, httpx2.Response] = {}
            self.requests: list[httpx2.Request] = []

    net = Internet()

    def look_up(host, *args):
        if host not in net.addresses:
            raise socket.gaierror
        return [(0, 0, 0, "", (address, 0)) for address in net.addresses[host]]

    def respond(request):
        net.requests.append(request)
        return net.pages[request.url.path]

    monkeypatch.setattr(web.socket, "getaddrinfo", look_up)
    monkeypatch.setattr(
        web,
        "_client",
        lambda: httpx2.Client(transport=httpx2.MockTransport(respond)),
    )
    return net


def html(text="hello"):
    return httpx2.Response(
        200, text=text, headers={"content-type": "text/html; charset=utf-8"}
    )


def redirect(location):
    return httpx2.Response(302, headers={"location": location})


def test_connects_to_the_checked_address(internet):
    internet.pages["/a"] = html()
    assert web.fetch("https://example.com/a?b=1") == ("text/html", b"hello")
    [request] = internet.requests
    assert str(request.url) == "https://93.184.216.34/a?b=1"
    assert request.headers["host"] == "example.com"
    assert request.extensions["sni_hostname"] == "example.com"


def test_follows_public_redirects(internet):
    internet.addresses = {**internet.addresses, "www.example.com": ["93.184.216.35"]}
    internet.pages = {"/a": redirect("https://www.example.com/b"), "/b": html()}
    web.fetch("http://example.com/a")
    assert [str(request.url) for request in internet.requests] == [
        "http://93.184.216.34/a",
        "https://93.184.216.35/b",
    ]


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
    ],
)
def test_private_addresses_are_refused(internet, address):
    internet.addresses = {
        "example.com": ["93.184.216.34"],
        "sneaky.test": ["93.184.216.34", address],
    }
    internet.pages = {"/": redirect("http://sneaky.test/secret")}
    with pytest.raises(web.FetchError, match="public website"):
        web.fetch("http://sneaky.test/")
    assert internet.requests == []
    with pytest.raises(web.FetchError, match="public website"):
        web.fetch("http://example.com/")
    assert len(internet.requests) == 1


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/",
        "file:///etc/passwd",
        "example.com",
        "http://",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
        "http://missing.test/",
        "http://[::1]/",
        "http://exa mple.com/",
        "http://example.com:port/",
    ],
)
def test_unusable_links_are_refused(internet, url):
    with pytest.raises(web.FetchError):
        web.fetch(url)
    assert internet.requests == []


def test_limits(internet, monkeypatch):
    internet.pages = {"/loop": redirect("/loop"), "/gone": httpx2.Response(404)}
    with pytest.raises(web.FetchError, match="redirects"):
        web.fetch("http://example.com/loop")
    with pytest.raises(web.FetchError, match="HTTP 404"):
        web.fetch("http://example.com/gone")
    monkeypatch.setattr(web, "MAX_PAGE_BYTES", 3)
    internet.pages["/big"] = html()
    with pytest.raises(web.FetchError, match="too large"):
        web.fetch("http://example.com/big")
