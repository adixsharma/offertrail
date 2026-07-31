from datetime import date, timedelta


def make_application(client, company_name="Stripe", role="Backend Engineer"):
    company = client.post("/api/companies", json={"name": company_name}).json()
    response = client.post(
        "/api/applications",
        json={"company_id": company["id"], "role_title": role},
    )
    assert response.status_code == 201
    return response.json()


def test_create_and_get_application(client):
    created = make_application(client)
    assert created["stage"] == "wishlist"
    assert created["company"]["name"] == "Stripe"

    fetched = client.get(f"/api/applications/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["role_title"] == "Backend Engineer"


def test_get_missing_application_returns_404(client):
    assert client.get("/api/applications/999").status_code == 404


def test_valid_transition_updates_stage(client):
    app_id = make_application(client)["id"]
    response = client.post(
        f"/api/applications/{app_id}/transition", json={"target": "applied"}
    )
    assert response.status_code == 200
    assert response.json()["stage"] == "applied"


def test_invalid_transition_returns_409(client):
    app_id = make_application(client)["id"]
    response = client.post(
        f"/api/applications/{app_id}/transition", json={"target": "offer"}
    )
    assert response.status_code == 409
    assert "Cannot move" in response.json()["detail"]


def test_allowed_transitions_endpoint(client):
    app_id = make_application(client)["id"]
    response = client.get(f"/api/applications/{app_id}/transitions")
    assert response.status_code == 200
    assert response.json() == ["applied", "withdrawn"]


def test_overdue_followups(client):
    app_id = make_application(client)["id"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    client.post(
        f"/api/applications/{app_id}/followups",
        json={"due_date": yesterday, "note": "Ping recruiter"},
    )
    client.post(
        f"/api/applications/{app_id}/followups",
        json={"due_date": tomorrow, "note": "Not due yet"},
    )

    overdue = client.get("/api/followups/overdue").json()
    assert len(overdue) == 1
    assert overdue[0]["note"] == "Ping recruiter"
    assert overdue[0]["company_name"] == "Stripe"


def test_stats_counts_by_stage(client):
    first = make_application(client, "Stripe")["id"]
    make_application(client, "Datadog")
    client.post(f"/api/applications/{first}/transition", json={"target": "applied"})

    stats = client.get("/api/stats").json()
    assert stats["total_applications"] == 2
    by_stage = {row["stage"]: row["count"] for row in stats["by_stage"]}
    assert by_stage["wishlist"] == 1
    assert by_stage["applied"] == 1


def test_analyze_returns_503_when_ollama_offline(client, monkeypatch):
    from app.services import fit_agent

    def boom(job_description):
        raise fit_agent.OllamaUnavailableError("Ollama is not reachable")

    monkeypatch.setattr(fit_agent, "run_fit_analysis", boom)
    app_id = make_application(client)["id"]
    response = client.post(
        f"/api/applications/{app_id}/analyze",
        json={"job_description": "A" * 40},
    )
    assert response.status_code == 503
    assert "Ollama" in response.json()["detail"]
