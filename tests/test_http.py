import httpx
import pytest

from app import http


def test_long_retry_after_releases_worker_and_throttles_next_job(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "600"})

    monkeypatch.setattr(http, "_next", {})
    monkeypatch.setattr(http.time, "sleep", lambda _: pytest.fail("worker blocked"))
    client = http.HTTP()
    client.close()
    with httpx.Client(transport=httpx.MockTransport(respond)) as connection:
        client.client = connection
        with pytest.raises(httpx.HTTPStatusError):
            client.get("https://example.test/a")
        with pytest.raises(http.CoolingDown):
            client.get("https://example.test/b")
        assert len(calls) == 1


def test_http_date_retry_after(monkeypatch):
    monkeypatch.setattr(http.time, "time", lambda: 0)
    assert http.retry_seconds("Thu, 01 Jan 1970 00:01:00 GMT", 0) == 60
    assert http.retry_seconds("unparseable", 1) == 4
