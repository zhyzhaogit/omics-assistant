"""Bounded timeout and transient-retry HTTP helpers for external bio REST calls."""

from __future__ import annotations

import time
from typing import Any

import requests

DEFAULT_BIO_HTTP_TIMEOUT: tuple[float, float] = (10.0, 30.0)
_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def request_with_retry(
    method: str,
    url: str,
    *,
    timeout: float | tuple[float, float] = DEFAULT_BIO_HTTP_TIMEOUT,
    max_retries: int = 2,
    **kwargs: Any,
) -> requests.Response:
    """Perform an external HTTP request with bounded timeout and transient backoff."""
    req_fn = requests.get if method.upper() == "GET" else requests.post
    retries = min(max(0, int(max_retries)), 3)
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = req_fn(url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            last_exc = exc
            if attempt >= retries:
                raise
            time.sleep(min(0.5 * (2**attempt), 2.0))
            continue
        if getattr(resp, "status_code", 200) in _TRANSIENT_STATUS_CODES and attempt < retries:
            close_fn = getattr(resp, "close", None)
            if callable(close_fn):
                close_fn()
            time.sleep(min(0.5 * (2**attempt), 2.0))
            continue
        return resp
    assert last_exc is not None
    raise last_exc


def get_with_retry(
    url: str,
    *,
    timeout: float | tuple[float, float] = DEFAULT_BIO_HTTP_TIMEOUT,
    max_retries: int = 2,
    **kwargs: Any,
) -> requests.Response:
    return request_with_retry("GET", url, timeout=timeout, max_retries=max_retries, **kwargs)


def post_with_retry(
    url: str,
    *,
    timeout: float | tuple[float, float] = DEFAULT_BIO_HTTP_TIMEOUT,
    max_retries: int = 2,
    **kwargs: Any,
) -> requests.Response:
    return request_with_retry("POST", url, timeout=timeout, max_retries=max_retries, **kwargs)
