import threading
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

# One shared host budget across jobs, including manual refreshes.
_lock = threading.Lock()
_next: dict[str, float] = {}
_DELAYS = {
    "api.igdb.com": 0.30,
    "api.steampowered.com": 0.45,
    "store.steampowered.com": 1.65,
    "api.rawg.io": 1.0,
}


class CoolingDown(Exception):
    """A publisher requested a pause longer than the in-process retry budget."""


def retry_seconds(value, attempt):
    if value.isdecimal():
        return int(value)
    if value:
        try:
            return max(1, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            pass
    return 2 ** (attempt + 1)


def _wait(host, cooldown=0):
    while True:
        with _lock:
            now = time.monotonic()
            due = _next.get(host, 0)
            if cooldown:
                _next[host] = max(due, now + cooldown)
                return
            if due <= now:
                _next[host] = now + _DELAYS.get(host, 2.0)
                return
            if due - now > 20:
                # Leave the worker available to other sources during long Retry-After periods.
                raise CoolingDown
        time.sleep(due - now)


class HTTP:
    def __init__(self):
        self.client = httpx.Client(
            timeout=httpx.Timeout(15, connect=8),
            follow_redirects=True,
            max_redirects=5,
            headers={"User-Agent": "GameDeck/1.0 (personal gaming dashboard)"},
        )

    def close(self):
        self.client.close()

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def request(self, method, url, *, allow_status=(), **kwargs):
        host = urlsplit(url).hostname or ""
        for attempt in range(3):
            _wait(host)
            try:
                response = self.client.request(method, url, **kwargs)
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
                continue
            if response.status_code in allow_status or response.status_code == 304:
                return response
            if response.status_code in (408, 429, 500, 502, 503, 504):
                retry = response.headers.get("retry-after", "")
                pause = max(1, retry_seconds(retry, attempt))
                _wait(host, pause)
                if attempt < 2 and pause <= 20:
                    continue
            return response.raise_for_status()
        raise RuntimeError("Retries exhausted")
