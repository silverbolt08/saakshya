"""The URL fetcher: allowlist, address and redirect checks, size cap, PDF check. No real network:
DNS is an injected resolver and HTTP an httpx.MockTransport."""

from pathlib import Path

import httpx
import pytest

from saakshya.ingest.fetch import FetchError, fetch_pdf, host_allowed, load_allowlist

REPO_ROOT = Path(__file__).resolve().parents[2]

ALLOW = ["sebi.gov.in", "bseindia.com", "web.archive.org"]
PDF = b"%PDF-1.7\n%test\n"


def public(host):
    return ["93.184.216.34"] if host != "evil.example" else ["151.101.1.1"]


def serve(routes):
    """routes: url -> httpx.Response (or callable)."""
    def handler(request: httpx.Request) -> httpx.Response:
        r = routes.get(str(request.url))
        if r is None:
            return httpx.Response(404)
        return r(request) if callable(r) else r
    return httpx.MockTransport(handler)


def fetch(url, routes, tmp_path, resolver=public, **kw):
    return fetch_pdf(url, tmp_path, allowlist=ALLOW, resolver=resolver, transport=serve(routes), **kw)


def test_a_missing_allowlist_allows_nothing(tmp_path):
    assert load_allowlist(tmp_path) == []


def test_repo_allowlist_loads():
    hosts = load_allowlist(REPO_ROOT / "config")
    assert "sebi.gov.in" in hosts and "web.archive.org" in hosts


@pytest.mark.parametrize("host,ok", [
    ("sebi.gov.in", True), ("www.sebi.gov.in", True), ("SEBI.GOV.IN", True),
    ("evilsebi.gov.in", False), ("sebi.gov.in.evil.com", False), ("example.com", False), ("", False),
])  # fmt: skip
def test_host_allowed(host, ok):
    assert host_allowed(host, ALLOW) is ok


def test_fetches_a_pdf(tmp_path):
    url = "https://www.sebi.gov.in/filings/rhp.pdf"
    got = fetch(url, {url: httpx.Response(200, content=PDF)}, tmp_path)
    assert got.path.read_bytes() == PDF
    assert got.requested_url == url and got.final_url == url
    assert got.size == len(PDF)
    assert got.fetched_at.tzinfo is not None


@pytest.mark.parametrize("url,why", [
    ("http://www.sebi.gov.in/a.pdf", "https"),
    ("https://example.com/a.pdf", "not on the allowlist"),
    ("https://www.sebi.gov.in:8443/a.pdf", "port"),
    ("https://user:pw@www.sebi.gov.in/a.pdf", "credentials"),
    ("ftp://www.sebi.gov.in/a.pdf", "https"),
    ("not a url", "https"),
])  # fmt: skip
def test_refuses_bad_urls(url, why, tmp_path):
    with pytest.raises(FetchError, match=why):
        fetch(url, {}, tmp_path)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "169.254.169.254", "192.168.0.5", "::1", "fc00::1"])
def test_refuses_hosts_that_resolve_to_private_addresses(ip, tmp_path):
    url = "https://www.sebi.gov.in/a.pdf"
    with pytest.raises(FetchError, match="not a public address"):
        fetch(url, {url: httpx.Response(200, content=PDF)}, tmp_path, resolver=lambda h: ["93.184.216.34", ip])


def test_refuses_unresolvable_host(tmp_path):
    def nowhere(host):
        raise OSError("no such host")
    with pytest.raises(FetchError, match="could not be resolved"):
        fetch("https://www.sebi.gov.in/a.pdf", {}, tmp_path, resolver=nowhere)


def test_follows_a_redirect_to_an_allowed_host(tmp_path):
    a, b = "https://www.bseindia.com/x", "https://www.bseindia.com/files/ad.pdf"
    got = fetch(a, {a: httpx.Response(302, headers={"location": "/files/ad.pdf"}),
                    b: httpx.Response(200, content=PDF)}, tmp_path)  # fmt: skip
    assert got.final_url == b and got.requested_url == a


def test_refuses_a_redirect_off_the_allowlist(tmp_path):
    a = "https://www.bseindia.com/x"
    routes = {a: httpx.Response(302, headers={"location": "https://evil.example/ad.pdf"})}
    with pytest.raises(FetchError, match="not on the allowlist"):
        fetch(a, routes, tmp_path)


def test_refuses_too_many_redirects(tmp_path):
    routes = {f"https://www.sebi.gov.in/{i}": httpx.Response(302, headers={"location": f"/{i + 1}"})
              for i in range(10)}  # fmt: skip
    with pytest.raises(FetchError, match="redirects"):
        fetch("https://www.sebi.gov.in/0", routes, tmp_path)


def test_refuses_http_errors(tmp_path):
    url = "https://www.sebi.gov.in/a.pdf"
    with pytest.raises(FetchError, match="404"):
        fetch(url, {url: httpx.Response(404)}, tmp_path)


def test_refuses_a_page_that_is_not_a_pdf(tmp_path):
    url = "https://www.sebi.gov.in/page"
    with pytest.raises(FetchError, match="not a PDF"):
        fetch(url, {url: httpx.Response(200, content=b"<html>hi</html>")}, tmp_path)


def test_refuses_an_oversized_file(tmp_path):
    url = "https://www.sebi.gov.in/big.pdf"
    with pytest.raises(FetchError, match="larger than"):
        fetch(url, {url: httpx.Response(200, content=PDF + b"x" * 5000)}, tmp_path, max_bytes=1000)
    assert list(tmp_path.iterdir()) == []


def test_sends_no_personal_details(tmp_path):
    url = "https://www.sebi.gov.in/a.pdf"
    seen = {}

    def capture(request):
        seen.update(request.headers)
        return httpx.Response(200, content=PDF)
    fetch(url, {url: capture}, tmp_path)
    assert seen["user-agent"].startswith("Saakshya")
    assert "cookie" not in seen and "authorization" not in seen
