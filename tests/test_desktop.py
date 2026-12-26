"""Desktop transport never grants access based on the loopback address alone."""

from urllib.parse import urlsplit

import httpx

from backend.desktop import doi_link, local_server
from backend.library import Library


def test_local_server(tmp_path):
    Library.create(tmp_path)
    with (
        local_server(tmp_path) as (origin, secret),
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert urlsplit(origin).hostname == "127.0.0.1"
        assert client.get("/api/papers").status_code == 403
        assert client.get("/").status_code == 403
        client.headers["X-LitMind-Session"] = secret
        assert client.get("/api/papers").json()["total"] == 0
        assert (
            client.get("/api/papers", headers={"Host": "localhost"}).status_code == 403
        )
        assert client.post("/api/papers", json={"title": "bad"}).status_code == 403
        client.headers["X-LitMind"] = "1"
        assert (
            client.post(
                "/api/papers",
                headers={"Origin": "https://example.org"},
                json={"title": "bad"},
            ).status_code
            == 403
        )
        assert client.post("/api/papers", json={"title": "ok"}).is_success
    with local_server(tmp_path) as (url, second):
        assert secret != second
        assert (
            httpx.get(
                url + "api/papers",
                headers={"X-LitMind-Session": secret},
                trust_env=False,
            ).status_code
            == 403
        )


def test_doi_links():
    assert doi_link("https://doi.org/10.1000/test")
    for url in [
        "file:///test",
        "https://example.org/10.1000/test",
        "https://doi.org@example.org/10.1/test",
        "javascript:alert(1)",
        "https://doi.org/",
    ]:
        assert not doi_link(url)
