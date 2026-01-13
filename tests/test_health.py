from __future__ import annotations


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["kb_configured"] in {"yes", "no"}
    assert body["llm_configured"] in {"yes", "no"}
    assert isinstance(body["llm_model"], str)
