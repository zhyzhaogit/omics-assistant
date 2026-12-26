"""Restricted cBioPortal read client for Omics Assistant.

Adapted from query_cbioportal in biomni/tool/database.py (Biomni Team,
Apache-2.0). Retains the workbench's pagination and retry limits. See NOTICE.
"""

import re
import time
from contextlib import closing

import requests

_API = "https://www.cbioportal.org/api"
_ID = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"
_READ_PATHS = {
    "GET": re.compile(
        rf"/studies(?:/{_ID}(?:/(?:patients|samples|clinical-data|clinical-attributes|molecular-profiles|sample-lists))?)?"
        rf"|/molecular-profiles/{_ID}/mutations|/sample-lists/{_ID}/sample-ids|/genes/{_ID}"
    ),
    "POST": re.compile(
        rf"/studies/{_ID}/(?:patients|samples|clinical-data)/fetch|/molecular-profiles/{_ID}/mutations/fetch"
    ),
}
_TRANSIENT = {429, 500, 502, 503, 504}


def query_cbioportal(
    endpoint: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    json_data: dict | list | None = None,
    max_retries: int = 2,
) -> dict:
    """Read one page from a supported API path. Pass filters separately via params or a POST body."""
    method = method.upper()
    if not isinstance(endpoint, str) or method not in _READ_PATHS or not _READ_PATHS[method].fullmatch(endpoint):
        return {"success": False, "error": "Unsupported cBioPortal method or endpoint"}
    if method == "GET" and json_data is not None:
        return {"success": False, "error": "Only POST fetch requests accept a JSON body"}

    try:
        filters = dict(params or {})
        filters["pageSize"] = min(500, max(1, int(filters.get("pageSize", 500))))
        if "pageNumber" in filters:
            filters["pageNumber"] = max(0, int(filters["pageNumber"]))
        retries = min(2, max(0, int(max_retries)))
    except (TypeError, ValueError, OverflowError):
        return {"success": False, "error": "Invalid pagination or retry limit"}

    url = _API + endpoint
    for attempt in range(retries + 1):
        try:
            if method == "GET":
                response = requests.get(url, params=filters, timeout=(10, 60), allow_redirects=False)
            else:
                response = requests.post(url, params=filters, json=json_data, timeout=(10, 60), allow_redirects=False)
            with closing(response):
                if 300 <= response.status_code < 400:
                    return {"success": False, "error": "cBioPortal redirects are disabled"}
                response.raise_for_status()
                return {"success": True, "result": response.json()}
        except (requests.RequestException, ValueError) as error:
            transient = isinstance(error, (requests.ConnectionError, requests.Timeout)) or (
                isinstance(error, requests.HTTPError)
                and error.response is not None
                and error.response.status_code in _TRANSIENT
            )
            if not transient or attempt == retries:
                return {"success": False, "error": str(error)}
            time.sleep(0.5 * 2**attempt)
