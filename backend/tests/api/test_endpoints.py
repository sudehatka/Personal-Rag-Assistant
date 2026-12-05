"""FastAPI HTTP endpoint testleri (TestClient)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_root_and_prometheus_metrics(api_client: TestClient) -> None:
    root = api_client.get("/")
    assert root.status_code == 200
    body = root.json()
    assert body["metrics"] == "/metrics"

    metrics = api_client.get("/metrics")
    assert metrics.status_code == 200
    assert "rag_http_requests_total" in metrics.text


def test_google_callback_rejects_invalid_state_and_escapes_xss(api_client: TestClient) -> None:
    resp = api_client.get(
        "/api/connectors/google/auth/callback?state=bad&code=123&error=<script>alert(1)</script>"
    )
    assert resp.status_code == 400
    assert "<script>alert(1)</script>" not in resp.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in resp.text


def test_desktop_status_endpoint(api_client: TestClient) -> None:
    resp = api_client.get("/api/connectors/desktop/status")
    assert resp.status_code == 200
    data = resp.json()
    assert ".pptx" in data["supported_extensions"]
    assert ".xlsx" in data["supported_extensions"]


def test_nonexistent_source_returns_404(api_client: TestClient) -> None:
    r_del = api_client.delete("/api/sources/does_not_exist_12345")
    assert r_del.status_code == 404
    r_patch = api_client.patch(
        "/api/sources/does_not_exist_12345/category",
        json={"category": "okul"},
    )
    assert r_patch.status_code == 404
