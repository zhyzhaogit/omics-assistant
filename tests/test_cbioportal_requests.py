from unittest.mock import Mock

import pytest
import requests

from omics_assistant.data_access import cbioportal


def test_cbioportal_passes_server_filters_pagination_and_timeout(monkeypatch):
    response = Mock(status_code=200, text='[{"sampleId":"S1"}]')
    response.json.return_value = [{"sampleId": "S1"}]
    response.raise_for_status.return_value = None
    get = Mock(return_value=response)
    post = Mock(return_value=response)
    monkeypatch.setattr(cbioportal.requests, "get", get)
    monkeypatch.setattr(cbioportal.requests, "post", post)

    result = cbioportal.query_cbioportal(
        endpoint="/molecular-profiles/study_mutations/mutations/fetch",
        method="POST",
        params={"pageNumber": 0, "pageSize": 2000},
        json_data=[{"sampleId": "S1", "entrezGeneId": 7157}],
    )

    assert result["success"] is True
    get.assert_not_called()
    post_call = post.call_args
    assert post_call.args == ("https://www.cbioportal.org/api/molecular-profiles/study_mutations/mutations/fetch",)
    assert post_call.kwargs["params"] == {"pageNumber": 0, "pageSize": 500}
    assert post_call.kwargs["json"] == [{"sampleId": "S1", "entrezGeneId": 7157}]
    assert post_call.kwargs["timeout"] == (10, 60)


def test_cbioportal_retries_transient_failure_only_within_cap(monkeypatch):
    failed = Mock(status_code=503, text="unavailable")
    failed.raise_for_status.side_effect = requests.HTTPError(response=failed)
    succeeded = Mock(status_code=200, text="[]")
    succeeded.json.return_value = []
    succeeded.raise_for_status.return_value = None
    post = Mock(side_effect=[failed, succeeded])
    monkeypatch.setattr(cbioportal.requests, "post", post)
    monkeypatch.setattr(cbioportal.time, "sleep", Mock())

    result = cbioportal.query_cbioportal(
        endpoint="/studies/study/patients/fetch",
        method="POST",
        json_data=["S1", "S2"],
        max_retries=20,
    )

    assert result["success"] is True
    assert post.call_count == 2
    assert all(call.kwargs["params"] == {"pageSize": 500} for call in post.call_args_list)
    assert all(call.kwargs["timeout"] == (10, 60) for call in post.call_args_list)


@pytest.mark.parametrize(
    ("method", "endpoint"),
    [
        ("GET", "https://example.org/studies"),
        ("GET", "//example.org/studies"),
        ("GET", "/studies/../patients"),
        ("GET", "/studies/%2e%2e/patients"),
        ("GET", "/studies?pageSize=10000"),
        ("GET", "/studies/study#fragment"),
        ("GET", "/users"),
        ("DELETE", "/studies/study"),
        ("POST", "/studies/study"),
        ("POST", "/admin/fetch"),
        ("GET", "/studies/study/clinical-data/fetch"),
    ],
)
def test_cbioportal_rejects_out_of_scope_requests(monkeypatch, method, endpoint):
    send = Mock(side_effect=AssertionError("Unexpected HTTP request"))
    monkeypatch.setattr(requests.Session, "send", send)
    result = cbioportal.query_cbioportal(endpoint, method=method)
    assert result["success"] is False
    send.assert_not_called()


def test_cbioportal_normalizes_one_page_without_mutating_filters(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = []
    get = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", get)
    params = {"pageNumber": 3, "pageSize": 0, "projection": "SUMMARY"}
    result = cbioportal.query_cbioportal("/studies/luad/patients", params=params)
    assert result["success"] is True
    get.assert_called_once()
    assert get.call_args.kwargs["params"] == {**params, "pageSize": 1}
    assert params["pageSize"] == 0


@pytest.mark.parametrize("kwargs", [{"params": {"pageSize": "bad"}}, {"json_data": ["S1"]}])
def test_cbioportal_rejects_invalid_get_inputs(monkeypatch, kwargs):
    get = Mock()
    monkeypatch.setattr(requests, "get", get)
    assert cbioportal.query_cbioportal("/studies", **kwargs)["success"] is False
    get.assert_not_called()
