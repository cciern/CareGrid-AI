from pathlib import Path

from fastapi.testclient import TestClient

from virtue_ai.api import create_app


CSV_HEADER = [
    "source_url",
    "name",
    "organization_type",
    "pk_unique_id",
    "content_table_id",
    "phone_numbers",
    "officialWebsite",
    "websites",
    "description",
    "address_city",
    "address_stateOrRegion",
    "address_country",
    "specialties",
    "procedure",
    "equipment",
    "capability",
    "unique_id",
]


def _write_fixture_csv(path: Path) -> None:
    row = [
        "https://facebook.com/high-risk-api",
        "API High Risk Hospital",
        "facility",
        "api_1",
        "ct_1",
        '["+233500020001"]',
        "",
        "[]",
        "",
        "Accra",
        "Greater Accra",
        "Ghana",
        "[]",
        "[]",
        "[]",
        '["Provides emergency surgery and ICU services"]',
        "api_row_1",
    ]
    lines = [",".join(CSV_HEADER), ",".join(row)]
    path.write_text("\n".join(lines), encoding="utf-8")


def test_required_voice_endpoints_roundtrip(tmp_path):
    app = create_app()
    client = TestClient(app)

    csv_path = tmp_path / "fixture.csv"
    _write_fixture_csv(csv_path)
    matrix_path = tmp_path / "compatibility.csv"
    matrix_path.write_text(
        "specialty,procedure_term,compatibility_score,risk_penalty_if_mismatch,rationale\n"
        "dentistry,root canal,0.95,0,Expected mapping\n",
        encoding="utf-8",
    )

    ingest_resp = client.post("/intelligence/ingest-csv", json={"csv_path": str(csv_path)})
    assert ingest_resp.status_code == 200

    matrix_resp = client.post(
        "/intelligence/compatibility-matrix",
        json={"matrix_path": str(matrix_path)},
    )
    assert matrix_resp.status_code == 200

    build_resp = client.post("/intelligence/build")
    assert build_resp.status_code == 200

    dashboard_resp = client.get("/dashboard/overview")
    assert dashboard_resp.status_code == 200
    overview = dashboard_resp.json()
    assert overview["summary"]["facility_count"] >= 1
    assert overview["facilities"]

    run_resp = client.post("/voice-verification/runs", json={"manual_trigger": True})
    assert run_resp.status_code == 200
    run = run_resp.json()
    assert run["task_ids"]

    task_id = run["task_ids"][0]
    task_resp = client.get(f"/voice-verification/tasks/{task_id}")
    assert task_resp.status_code == 200
    facility_id = task_resp.json()["facility_canonical_id"]

    facility_dashboard_resp = client.get(f"/dashboard/facilities/{facility_id}")
    assert facility_dashboard_resp.status_code == 200
    facility_dashboard = facility_dashboard_resp.json()
    assert "risk_score" in facility_dashboard
    assert "risk_reasoning" in facility_dashboard
    assert "call_to_action" in facility_dashboard
    assert "claim_reasoning" in facility_dashboard

    approve_resp = client.post(
        f"/voice-verification/tasks/{task_id}/approve",
        json={"reviewer_id": "rev_api"},
    )
    assert approve_resp.status_code == 200

    execute_resp = client.post(
        f"/voice-verification/tasks/{task_id}/execute-call",
        json={
            "outcome": "completed",
            "transcript": "No, we do not provide emergency surgery currently",
            "agent_confidence": 0.9,
        },
    )
    assert execute_resp.status_code == 200

    history_resp = client.get(f"/voice-verification/facilities/{facility_id}/history")
    assert history_resp.status_code == 200
    history = history_resp.json()
    assert history["proposals"]

    proposal_id = history["proposals"][0]["proposal_id"]
    decision_resp = client.post(
        f"/voice-verification/proposals/{proposal_id}/decision",
        json={
            "reviewer_id": "rev_api",
            "decision": "approve",
            "comment": "validated",
        },
    )
    assert decision_resp.status_code == 200
