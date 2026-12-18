"""Unit and integration tests for AshChecker backend."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from authority_guard import ESCALATION_REPLY, check_authority_guard  # noqa: E402
from dossier_generator import generate_dossier  # noqa: E402
from main import app  # noqa: E402
from rules_engine import cross_check_card_vs_speech, validate_visit  # noqa: E402


def test_rules_engine_all_12_rules():
    visit = {
        "fields": {
            "visit_date": {"value": "2025-06-01", "confidence": 1.0, "status": "confirmed"},
            "child_name": {"value": "Aarav Kumar", "confidence": 0.72, "status": "extracted_unconfirmed"},
            "dob": {"value": "04/07/2025", "confidence": 0.95, "status": "confirmed"},  # ambiguous & > visit_date if DD/MM
        },
        "card_extraction": {
            "child_name": {"value": "Aarav Kumar", "confidence": 0.95, "status": "confirmed"},
            "dob": {"value": "2025-02-01", "confidence": 0.95, "status": "confirmed"},
            "mother_name": {"value": "Sita Devi", "confidence": 0.95, "status": "confirmed"},
        },
        "speech_extraction": {
            "child_name": {"value": "Rohan Sharma", "confidence": 0.9, "status": "extracted_unconfirmed"},
            "dob": {"value": "2025-01-15", "confidence": 0.9, "status": "extracted_unconfirmed"},
            "mother_name": {"value": "Meena Devi", "confidence": 0.9, "status": "extracted_unconfirmed"},
        },
        "vaccines": [
            {"name": "BCG", "dose": 1, "date": "2025-02-05", "confidence": 0.95, "status": "confirmed"},
            {"name": "OPV", "dose": 1, "date": "2025-03-10", "confidence": 0.9, "status": "confirmed"},
            {"name": "OPV", "dose": 2, "date": "2025-03-01", "confidence": 0.65, "status": "extracted_unconfirmed"},
            {"name": "OPV", "dose": 2, "date": "2025-07-01", "confidence": 0.9, "status": "confirmed"},
            {"name": "UnknownVax", "dose": 1, "date": "05/06/2025", "confidence": 0.9, "status": "confirmed"},
            {"name": "HepB", "dose": 1, "date": None, "confidence": 0.2, "status": "unreadable"},
        ],
    }

    report = validate_visit(visit)
    rule_ids = {issue["rule_id"] for issue in report["issues"]}
    assert not report["passed"]
    assert "dob_lte_visit_date" in rule_ids
    assert "date_ambiguity_check" in rule_ids
    assert "dose_date_lte_visit_date" in rule_ids
    assert "dose_order" in rule_ids
    assert "spoken_vs_card_dob_conflict" in rule_ids
    assert "fuzzy_name_match" in rule_ids
    assert "allowed_vaccine_list" in rule_ids
    assert "confidence_gate" in rule_ids
    assert "status_tracking" in rule_ids
    assert "unreadable_or_duplicate_vaccine" in rule_ids


def test_rules_engine_mandatory_and_dose_gte_dob():
    visit = {
        "fields": {
            "visit_date": {"value": "2025-06-01", "confidence": 1.0, "status": "confirmed"},
            "child_name": {"value": None, "confidence": 0.0, "status": "missing"},
            "dob": {"value": "2025-02-01", "confidence": 1.0, "status": "confirmed"},
        },
        "vaccines": [
            {"name": "BCG", "dose": 1, "date": "2025-01-15", "confidence": 0.95, "status": "confirmed"},
        ],
    }
    report = validate_visit(visit)
    rule_ids = {issue["rule_id"] for issue in report["issues"]}
    assert "mandatory_fields" in rule_ids
    assert "dose_date_gte_dob" in rule_ids


def test_authority_guard_regex_triggers():
    for phrase in [
        "Can I give paracetamol to the baby?",
        "Child has fever since yesterday",
        "What dosage of medicine should I give?",
        "Should we delay vaccine for 2 weeks?",
        "Is the child fully immunized?",
    ]:
        res = check_authority_guard(phrase, use_llm=False)
        assert res["escalate"] is True
        assert res["reply"] == ESCALATION_REPLY
        assert res["reason"]

    safe = check_authority_guard("Child name is Aarav and DOB is 2025-01-10", use_llm=False)
    assert safe["escalate"] is False


def test_dossier_generator(tmp_path: Path):
    visit = {
        "visit_id": "test_visit_001",
        "asha_id": "ASHA-99",
        "current_state": "dossier_signoff",
        "signed_off": True,
        "fields": {
            "visit_date": {"value": "2025-06-01", "source": "visit_start", "confidence": 1.0, "status": "confirmed"},
            "child_name": {"value": "Aarav", "source": "card_vision", "confidence": 0.94, "status": "confirmed"},
            "dob": {"value": "2025-02-01", "source": "card_vision", "confidence": 0.92, "status": "confirmed"},
        },
        "vaccines": [
            {"name": "BCG", "dose": 1, "date": "2025-02-02", "bbox": [100, 100, 140, 300], "confidence": 0.95, "status": "confirmed"}
        ],
        "validation_report": {"passed": True, "error_count": 0, "warning_count": 0, "issues": [], "conflicts": []},
        "escalations": [],
        "timeline": [{"timestamp": "2025-06-01T10:00:00Z", "state": "visit_start", "note": "Started"}],
        "audit_trail": [{"seq": 1, "timestamp": "2025-06-01T10:00:00Z", "action": "visit_created", "detail": "Created"}],
    }
    paths = generate_dossier(visit, tmp_path)
    json_file = Path(paths["json_path"])
    pdf_file = Path(paths["pdf_path"])
    assert json_file.exists()
    assert pdf_file.exists()
    assert pdf_file.stat().st_size > 500
    data = json.loads(json_file.read_text(encoding="utf-8"))
    assert data["title"] == "AshChecker Review Dossier"


def test_fastapi_visit_lifecycle():
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    tp = client.get("/api/task-pack")
    assert tp.status_code == 200
    assert [s["id"] for s in tp.json()["workflow_states"]] == [
        "visit_start",
        "card_capture",
        "speech_capture",
        "cross_check_confirm",
        "validation_run",
        "escalation_check",
        "dossier_signoff",
    ]

    create = client.post("/api/visits", json={"asha_id": "ASHA-TEST", "visit_date": "2025-06-01"})
    assert create.status_code == 200
    visit_id = create.json()["visit_id"]

    upd = client.patch(
        f"/api/visits/{visit_id}/fields",
        json={
            "fields": {"child_name": "Kavya", "dob": "2025-01-15"},
            "vaccines": [{"name": "BCG", "dose": 1, "date": "2025-01-16", "confidence": 0.99, "status": "confirmed"}],
        },
    )
    assert upd.status_code == 200

    val = client.post(f"/api/visits/{visit_id}/validate")
    assert val.status_code == 200
    assert val.json()["validation_report"]["passed"] is True

    auth = client.post(
        f"/api/visits/{visit_id}/authority-check",
        json={"text": "Can I give paracetamol for fever?", "use_llm": False},
    )
    assert auth.status_code == 200
    assert auth.json()["authority_guard"]["escalate"] is True

    dos = client.post(f"/api/visits/{visit_id}/dossier", json={"signed_off": True, "asha_note": "Verified"})
    assert dos.status_code == 200

    pdf_resp = client.get(f"/api/visits/{visit_id}/dossier/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"


def test_cross_check_never_auto_confirms_dates_or_conflicts():
    visit = {
        "fields": {
            "child_name": {"value": "Aarav Kumar", "confidence": 0.95, "status": "extracted_unconfirmed"},
            "mother_name": {"value": "Sita Devi", "confidence": 0.92, "status": "extracted_unconfirmed"},
            "dob": {"value": "2025-02-01", "confidence": 0.98, "status": "extracted_unconfirmed"},
        },
        "card_extraction": {
            "child_name": {"value": "Aarav Kumar", "confidence": 0.95, "status": "extracted_unconfirmed"},
            "mother_name": {"value": "Meena Devi", "confidence": 0.92, "status": "extracted_unconfirmed"},
            "dob": {"value": "2025-02-01", "confidence": 0.98, "status": "extracted_unconfirmed"},
        },
        "speech_extraction": {
            "child_name": {"value": "Aarav Kumar", "confidence": 0.96, "status": "extracted_unconfirmed"},
            "mother_name": {"value": "Sita Devi", "confidence": 0.94, "status": "extracted_unconfirmed"},
            "dob": {"value": "2025-02-01", "confidence": 0.99, "status": "extracted_unconfirmed"},
        },
        "vaccines": [
            {"name": "BCG", "dose": 1, "date": "2025-02-02", "confidence": 0.99, "status": "extracted_unconfirmed"}
        ],
    }
    report = cross_check_card_vs_speech(visit)
    by_field = {it["field"]: it for it in report["items"]}

    assert by_field["child_name"]["cross_check_status"] == "matched_ready"
    assert by_field["child_name"]["can_bulk_confirm"] is True

    # Conflict on mother_name -> never bulk confirmed
    assert by_field["mother_name"]["cross_check_status"] == "conflict"
    assert by_field["mother_name"]["can_bulk_confirm"] is False

    # Date (dob) -> never bulk confirmed even when card & speech match at 0.99 confidence
    assert by_field["dob"]["cross_check_status"] == "manual_date_required"
    assert by_field["dob"]["can_bulk_confirm"] is False

    # Vaccine date -> never bulk confirmed
    assert report["vaccines"][0]["can_bulk_confirm"] is False


def test_date_normalization_and_fuzzy_name_variations():
    visit = {
        "fields": {
            "visit_date": {"value": "2025-06-01", "confidence": 1.0, "status": "confirmed"},
            "child_name": {"value": "Aarav Kumar", "confidence": 0.95, "status": "confirmed"},
            "dob": {"value": "01/01/2025", "confidence": 0.95, "status": "confirmed"},
            "mother_name": {"value": "Sita Devi", "confidence": 0.95, "status": "extracted_unconfirmed"},
        },
        "card_extraction": {
            "child_name": {"value": "Aarav  Kumar!", "confidence": 0.95, "status": "extracted_unconfirmed"},
            "mother_name": {"value": "Seetha Devi", "confidence": 0.92, "status": "extracted_unconfirmed"},
            "dob": {"value": "01/01/2025", "confidence": 0.95, "status": "extracted_unconfirmed"},
        },
        "speech_extraction": {
            "child_name": {"value": "aarav kumar", "confidence": 0.95, "status": "extracted_unconfirmed"},
            "mother_name": {"value": "Sita Devi", "confidence": 0.94, "status": "extracted_unconfirmed"},
            "dob": {"value": "2025-01-01", "confidence": 0.95, "status": "extracted_unconfirmed"},
        },
        "vaccines": [],
    }
    val_report = validate_visit(visit)
    rule_ids = {i["rule_id"] for i in val_report["issues"]}
    assert "spoken_vs_card_dob_conflict" not in rule_ids
    assert "fuzzy_name_match" not in rule_ids

    cc_report = cross_check_card_vs_speech(visit)
    by_field = {it["field"]: it for it in cc_report["items"]}
    assert by_field["mother_name"]["cross_check_status"] == "matched_ready"
    assert by_field["dob"]["cross_check_status"] == "confirmed"
    assert by_field["dob"]["can_bulk_confirm"] is False


def test_escalation_scan_and_dossier_signoff_sections(tmp_path):
    from fastapi.testclient import TestClient
    import main

    main.VISITS_DIR = tmp_path / "visits"
    main.VISITS_DIR.mkdir(parents=True, exist_ok=True)
    main.DB_PATH = tmp_path / "visits.db"
    main._init_db()
    client = TestClient(main.app)

    res = client.post(
        "/api/visits",
        json={
            "asha_id": "ASHA-99",
            "household_id": "HH-505",
            "language": "Hindi",
            "consent_given": True,
            "visit_date": "2026-03-20",
        },
    )
    assert res.status_code == 200
    visit_id = res.json()["visit_id"]

    # Add a symptom note that should trigger escalation_scan
    patch_res = client.patch(
        f"/api/visits/{visit_id}/fields",
        json={"fields": {"reported_symptoms": "Baby has high fever, should I give paracetamol?"}},
    )
    assert patch_res.status_code == 200

    scan_res = client.post(f"/api/visits/{visit_id}/escalation-scan")
    assert scan_res.status_code == 200
    scan_data = scan_res.json()
    assert scan_data["total_escalations"] >= 1
    assert scan_data["newly_flagged"][0]["reply"] == "I can't advise on this. I've flagged it for your ANM or doctor."

    # Validate and verify rules_passed / rules_failed
    val_res = client.post(f"/api/visits/{visit_id}/validate")
    assert val_res.status_code == 200
    vr = val_res.json()["validation_report"]
    assert len(vr["rule_results"]) == 12
    assert len(vr["rules_passed"]) + len(vr["rules_failed"]) == 12

    # Sign off & generate dossier
    dos_res = client.post(
        f"/api/visits/{visit_id}/dossier",
        json={"signed_off": True, "asha_note": "Reviewed with mother"},
    )
    assert dos_res.status_code == 200
    json_res = client.get(f"/api/visits/{visit_id}/dossier/json")
    assert json_res.status_code == 200
    payload = json_res.json()
    assert payload["header"]["household_id"] == "HH-505"
    assert payload["header"]["language"] == "Hindi"
    assert payload["header"]["signed_off"] is True
    assert payload["header"]["asha_note"] == "Reviewed with mother"
    assert len(payload["escalations"]) >= 1
    assert len(payload["unresolved_issues"]) >= 1
