"""Shared helper for calling JSON APIs safely (used by all three ingestion scripts)."""
import logging
import time

import requests

log = logging.getLogger(__name__)


class ApiError(RuntimeError):
    """Raised when an API keeps failing after all retries."""


def get_json(url: str, params: dict, headers: dict | None = None, session=None, retries: int = 3) -> dict:
    """GET a URL and return its JSON. Retries with growing waits, then stops with a clear error."""
    session = session or requests.Session()
    for attempt in range(1, retries + 1):
        try:
            response = session.get(url, params=params, headers=headers or {}, timeout=60)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as err:
            log.warning("Request failed (attempt %s/%s): %s", attempt, retries, err)
            if attempt < retries:
                time.sleep(10 * attempt)  # backoff: wait 10 s, then 20 s
    raise ApiError(f"API request to {url} failed after {retries} attempts")
