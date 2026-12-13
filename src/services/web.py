"""Downloads web pages that teachers link to.

The address comes from a user, so this only connects to public addresses, and
checks again on every redirect.
"""

import ipaddress
import socket
import time

import httpx2

MAX_PAGE_BYTES = 4 * 1024 * 1024
MAX_REDIRECTS = 5
MAX_SECONDS = 20


class FetchError(Exception):
    """The page cannot be used. The message is shown to the teacher."""


def fetch(url: str) -> tuple[str, bytes]:
    """Return the page's media type and content."""
    deadline = time.monotonic() + MAX_SECONDS
    try:
        with _client() as client:
            target = httpx2.URL(url)
            for _ in range(MAX_REDIRECTS + 1):
                with client.stream("GET", **_pin(target)) as response:
                    if response.has_redirect_location:
                        target = target.join(response.headers["location"])
                        continue
                    return _read(response, deadline)
    except httpx2.TimeoutException as exc:
        raise FetchError("The page took too long to load") from exc
    except (httpx2.HTTPError, httpx2.InvalidURL, UnicodeError) as exc:
        raise FetchError("The page could not be opened") from exc
    raise FetchError("The link redirects too many times")


def _read(response: httpx2.Response, deadline: float) -> tuple[str, bytes]:
    if response.status_code != 200:
        raise FetchError(f"The page could not be opened (HTTP {response.status_code})")
    content = bytearray()
    for chunk in response.iter_bytes():
        content += chunk
        if len(content) > MAX_PAGE_BYTES:
            raise FetchError("The page is too large")
        if time.monotonic() > deadline:
            raise FetchError("The page took too long to load")
    media_type = response.headers.get("content-type", "").split(";")[0]
    return media_type.strip().lower(), bytes(content)


def _client() -> httpx2.Client:
    return httpx2.Client(
        timeout=10,
        trust_env=False,  # a proxy would look names up itself, skipping the check
        headers={"User-Agent": "Mozilla/5.0 (compatible; AssenzoBot/1.0)"},
    )


def _pin(url: httpx2.URL) -> dict:
    """Request arguments that connect to the exact address that was checked.

    Letting the client look the name up again would allow a different answer.
    """
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise FetchError("Enter a full link that starts with https://")
    if url.port not in (None, 80, 443):
        raise FetchError("Links to unusual ports are not supported")
    return {
        "url": url.copy_with(host=_public_address(url.host)),
        "headers": {"Host": url.netloc.decode("ascii")},
        "extensions": {"sni_hostname": url.raw_host.decode("ascii")},
    }


def _public_address(host: str) -> str:
    try:
        # IPv4 only: IPv6 has several ways to wrap a private IPv4 address.
        found = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as exc:
        raise FetchError("The website could not be found") from exc
    addresses = [ipaddress.ip_address(entry[4][0]) for entry in found]
    if not all(address.is_global and not address.is_multicast for address in addresses):
        raise FetchError("This link does not point to a public website")
    return str(addresses[0])
