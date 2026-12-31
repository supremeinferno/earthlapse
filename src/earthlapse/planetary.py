"""Short-lived permission to read the Planetary Computer's public Sentinel-2 files."""

import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from .place import USER_AGENT
from .stac import temporary_status

FILES = "https://sentinel2l2a01.blob.core.windows.net/sentinel2-l2/"
TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel2l2a01/sentinel2-l2"

# One token covers all the files in this container. A batch of workers needs only one request.
_lock = threading.Lock()
_token = ""
_expires = datetime.min.replace(tzinfo=timezone.utc)
_failure: tuple[float, str] | None = None


def _fresh_token() -> tuple[str, datetime]:
    """Retry a short outage just as we do when searching the catalogue."""
    for attempt in range(3):
        request = urllib.request.Request(TOKEN_URL, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                answer = json.load(response)
            expires = datetime.fromisoformat(answer["msft:expiry"])
            token = answer["token"]
            if not isinstance(token, str) or not token or expires.tzinfo is None:
                raise ValueError
            return token, expires
        except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError) as error:
            if isinstance(error, urllib.error.HTTPError) and not temporary_status(error.code):
                raise
            if attempt == 2:
                if isinstance(error, OSError):
                    raise
                raise ConnectionError("couldn't read the Planetary Computer's access token") from error
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def signed(href: str, rejected: str | None = None) -> str:
    """Sign just before reading. If several readers get a 403, only the first renews the token."""
    global _token, _expires, _failure
    if not href.startswith(FILES):
        raise ConnectionError("unexpected location for a Planetary Computer picture")
    with _lock:
        if not _token or _expires <= datetime.now(timezone.utc) + timedelta(minutes=1) or rejected == f"{href}?{_token}":
            if _failure is not None and time.monotonic() < _failure[0]:
                raise ConnectionError(_failure[1])
            try:
                _token, _expires = _fresh_token()
            except OSError as error:
                # Share the failure with waiting readers without retaining the traceback.
                _token = ""
                _failure = time.monotonic() + 60, str(error)
                raise
            _failure = None
        return f"{href}?{_token}"
