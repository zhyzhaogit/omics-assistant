from unittest.mock import Mock

import requests
from biomni.tool import database


def test_cbioportal_passes_server_filters_pagination_and_timeout(monkeypatch):
    response = Mock(text='[{"sampleId":"S1"}]')
    response.json.return_value = [{"sampleId": "S1"}]
    response.raise_for_status.return_value = None
    get = Mock(return_value=response)
    post = Mock(return_value=response)
    monkeypatch.setattr(database.requests, "get", get)
    monkeypatch.setattr(database.requests, "post", post)

    result = database.query_cbioportal(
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
    transient_response = Mock(status_code=503)
    transient_error = requests.HTTPError(response=transient_response)
    failed = Mock(text="unavailable")
    failed.raise_for_status.side_effect = transient_error
    succeeded = Mock(text="[]")
    succeeded.json.return_value = []
    succeeded.raise_for_status.return_value = None
    post = Mock(side_effect=[failed, succeeded])
    monkeypatch.setattr(database.requests, "post", post)
    monkeypatch.setattr(database.time, "sleep", Mock())

    result = database.query_cbioportal(
        endpoint="/studies/study/patients/fetch",
        method="POST",
        json_data=["S1", "S2"],
        max_retries=20,
    )

    assert result["success"] is True
    assert post.call_count == 2
    assert all(call.kwargs["timeout"] == (10, 60) for call in post.call_args_list)
