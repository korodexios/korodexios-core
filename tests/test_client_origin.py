"""Who is asking: local, secure, client address (a proxy on the same host is not local)."""

from __future__ import annotations

from email.message import Message

import pytest

from korodexios_core.kernel.client_origin import (
    FORWARD_HEADERS,
    client_address,
    is_local,
    is_secure,
)


def test_a_proxy_on_the_same_host_is_not_local():
    assert is_local("127.0.0.1", {"Host": "127.0.0.1:8765"}) is True
    assert is_local("127.0.0.1", {"Host": "kdx.example.org"}) is False
    assert (
        is_local("127.0.0.1", {"Host": "127.0.0.1:8765", "X-Forwarded-For": "203.0.113.9"}) is False
    )


@pytest.mark.parametrize(
    "host", ["[::1]:8765", "localhost", "LOCALHOST:80", "127.0.0.5:1", "[::1]"]
)
def test_loopback_host_forms_are_local(host):
    assert is_local("127.0.0.1", {"host": host}) is True


@pytest.mark.parametrize("host", ["", "10.0.0.1:80", "localhost.example.org", "[::2]:1"])
def test_other_hosts_are_not_local(host):
    assert is_local("127.0.0.1", {"Host": host}) is False


def test_missing_host_or_remote_peer_is_not_local():
    assert is_local("127.0.0.1", {}) is False
    assert is_local("::1", {"Host": "localhost"}) is True
    assert is_local("192.168.1.5", {"Host": "localhost"}) is False
    assert is_local("not-an-ip", {"Host": "localhost"}) is False


@pytest.mark.parametrize("name", FORWARD_HEADERS)
def test_any_forward_header_makes_a_request_not_local(name):
    assert is_local("127.0.0.1", {"Host": "localhost", name.lower(): "x"}) is False


def test_headers_may_be_an_email_message():
    msg = Message()
    msg["HOST"] = "localhost:1"
    assert is_local("127.0.0.1", msg) is True
    msg["x-forwarded-for"] = "1.2.3.4"
    assert is_local("127.0.0.1", msg) is False


def test_forwarded_for_is_read_only_from_a_trusted_proxy():
    h = {"X-Forwarded-For": "203.0.113.9, 10.0.0.2"}
    assert client_address("10.0.0.2", h, []) == "10.0.0.2"
    assert client_address("10.0.0.2", h, ["10.0.0.0/8"]) == "203.0.113.9"


def test_client_address_takes_the_rightmost_untrusted_hop():
    h = {"x-forwarded-for": "6.6.6.6, 203.0.113.9, 10.0.0.3"}
    assert client_address("10.0.0.2", h, ["10.0.0.0/8"]) == "203.0.113.9"
    assert client_address("10.0.0.2", {"X-Forwarded-For": "10.0.0.3"}, ["10.0.0.0/8"]) == "10.0.0.2"
    assert client_address("10.0.0.2", {"X-Forwarded-For": "junk"}, ["10.0.0.0/8"]) == "10.0.0.2"
    assert client_address("10.0.0.2", {}, ["10.0.0.0/8"]) == "10.0.0.2"
    assert client_address("1.1.1.1", h, ["10.0.0.0/8"]) == "1.1.1.1"


def test_secure_through_a_trusted_proxy_or_tls():
    assert is_secure(
        "10.0.0.2", {"X-Forwarded-Proto": "https"}, tls=False, trusted=["10.0.0.2"], public_url=""
    )
    assert not is_secure(
        "10.0.0.3", {"X-Forwarded-Proto": "https"}, tls=False, trusted=["10.0.0.2"], public_url=""
    )
    assert is_secure("1.2.3.4", {}, tls=True, trusted=[], public_url="")


def test_secure_by_public_url_matching_host():
    url = "https://kdx.example.org"
    assert is_secure("1.2.3.4", {"Host": "kdx.example.org"}, tls=False, trusted=[], public_url=url)
    assert is_secure(
        "1.2.3.4", {"Host": "KDX.example.org:443"}, tls=False, trusted=[], public_url=url
    )
    assert not is_secure("1.2.3.4", {"Host": "other.org"}, tls=False, trusted=[], public_url=url)
    assert not is_secure(
        "1.2.3.4",
        {"Host": "kdx.example.org"},
        tls=False,
        trusted=[],
        public_url="http://kdx.example.org",
    )
    assert not is_secure("1.2.3.4", {}, tls=False, trusted=[], public_url=url)
    assert not is_secure(
        "10.0.0.2", {"X-Forwarded-Proto": "http"}, tls=False, trusted=["10.0.0.2"], public_url=""
    )


def test_trusted_proxies_must_be_addresses_or_cidrs():
    from korodexios_core.kernel.client_origin import clean_trusted_proxies

    assert clean_trusted_proxies([" 10.0.0.0/8 ", "::1", ""]) == ("10.0.0.0/8", "::1")
    with pytest.raises(ValueError, match="trusted_proxies"):
        clean_trusted_proxies(["proxy.lan"])


def test_public_url_is_empty_or_http_url():
    from korodexios_core.kernel.client_origin import clean_public_url

    assert clean_public_url("") == ""
    assert clean_public_url("https://kdx.example.org/") == "https://kdx.example.org"
    for bad in ("kdx.example.org", "ftp://x.org", "https://"):
        with pytest.raises(ValueError, match="public_url"):
            clean_public_url(bad)
