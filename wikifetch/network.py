import random
import threading
import time
from datetime import UTC
from email.utils import parsedate_to_datetime

import requests

from . import __version__


class Cancelled(Exception):
    pass


class Temporary(Exception):
    def __init__(self, message, delay=0):
        super().__init__(message)
        self.delay = delay


def retry_after(value):
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
            return max(0, dt.replace(tzinfo=dt.tzinfo or UTC).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return 0


class Network:
    def __init__(self, opt, stop, emit):
        self.opt, self.stop, self.emit = opt, stop, emit
        self.lock = threading.Lock()
        self.local = threading.local()
        self.sessions = []
        self.api_next = self.media_next = self.pause_until = 0
        self.transferred = 0
        self.last_report = 0

    def close(self):
        for session in self.sessions:
            session.close()

    def wait(self, delay=0):
        if self.stop.wait(max(0, delay)):
            raise Cancelled()

    def throttle(self, count):
        with self.lock:
            self.media_next = max(time.monotonic(), self.media_next) + 8 * count / (
                self.opt.mbps * 1_000_000
            )
            until = self.media_next
            self.transferred += count
            if time.monotonic() - self.last_report >= 0.2:
                self.emit("traffic", bytes=self.transferred)
                self.last_report = time.monotonic()
        self.wait(until - time.monotonic())

    def get(self, url, **kwargs):
        while True:
            with self.lock:
                delay = self.pause_until - time.monotonic()
            self.wait(delay)
            if delay <= 0:
                break
        if not hasattr(self.local, "session"):
            session = requests.Session()
            session.headers.update(
                {
                    "User-Agent": f"WikiFetch/{__version__} ({self.opt.contact}) requests/{requests.__version__}",
                    "Accept-Encoding": "gzip",
                }
            )
            self.sessions.append(session)
            self.local.session = session
        response = self.local.session.get(url, timeout=(8, 30), allow_redirects=False, **kwargs)
        if response.status_code in (408, 425, 429) or response.status_code >= 500:
            response.close()
            raise Temporary(
                f"HTTP {response.status_code}", retry_after(response.headers.get("Retry-After"))
            )
        if response.is_redirect:
            response.close()
            raise ValueError("Unexpected redirect. Check the wiki or file URL.")
        return response

    def retry(self, operation, label):
        for attempt in range(self.opt.retries + 1):
            self.wait()
            try:
                return operation()
            except (requests.HTTPError, requests.exceptions.SSLError):
                raise
            except (Temporary, requests.RequestException) as exc:
                delay = (
                    max(getattr(exc, "delay", 0), min(120, 5 * 2 ** min(attempt, 5)))
                    + random.random()
                )
                with self.lock:
                    self.pause_until = max(self.pause_until, time.monotonic() + delay)
                if attempt == self.opt.retries:
                    raise
                self.emit(
                    "retry",
                    name=label,
                    detail=f"{exc} · retry {attempt + 1}/{self.opt.retries} in {delay:.1f}s",
                )
                self.wait(delay)

    def query(self, host, params):
        def request():
            self.wait(self.api_next - time.monotonic())
            start = time.monotonic()
            try:
                with self.get(
                    f"https://{host}/w/api.php",
                    params={
                        "action": "query",
                        "format": "json",
                        "formatversion": 2,
                        "maxlag": 5,
                        "uselang": "en",
                        **params,
                    },
                ) as response:
                    response.raise_for_status()
                    data = response.json()
                    if "error" in data:
                        error = data["error"]
                        if error["code"] in ("maxlag", "ratelimited", "readonly") or error[
                            "code"
                        ].startswith("internal_api_error"):
                            raise Temporary(
                                error["info"], retry_after(response.headers.get("Retry-After"))
                            )
                        raise ValueError(error["info"])
                    return data
            finally:
                end = time.monotonic()
                self.api_next = end + (5 if end - start > 1 else 0.32)

        return self.retry(request, host)
