import json

from tools.stress import _stress_profiles, _workloads
from tools.stress._stress_profiles import LargeResponseStress, MSearchStress


def test_large_response_requests_full_search_page(monkeypatch):
    requests = []

    def fake_http_request(*args, **kwargs):
        requests.append((args, kwargs))
        return 200, b"{}"

    monkeypatch.setattr(_workloads, "http_request", fake_http_request)
    workload = LargeResponseStress("http://gateway", "index", "benchmark")

    operation, status, response = workload._op()

    assert (operation, status, response) == ("_search", 200, b"{}")
    assert requests[0][0][2] == "/index/_search"
    assert requests[0][0][3]["size"] == 5000


def test_msearch_sends_ten_ndjson_searches(monkeypatch):
    requests = []

    def fake_http_request(*args, **kwargs):
        requests.append((args, kwargs))
        return 200, b"{}"

    monkeypatch.setattr(_stress_profiles, "http_request", fake_http_request)
    workload = MSearchStress("http://gateway", "index", "benchmark")

    operation, status, response = workload._op()

    assert (operation, status, response) == ("_msearch", 200, b"{}")
    args, kwargs = requests[0]
    lines = args[3].splitlines()
    assert len(lines) == 20
    assert all(json.loads(lines[index]) == {} for index in range(0, 20, 2))
    assert all(json.loads(lines[index])["size"] == 10 for index in range(1, 20, 2))
    assert kwargs["content_type"] == "application/x-ndjson"
