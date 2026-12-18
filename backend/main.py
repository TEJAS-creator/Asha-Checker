"""FastAPI backend for AshChecker powered by Groq Cloud API."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import sqlite3
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from authority_guard import check_authority_guard
from dossier_generator import generate_dossier
from groq_client import extract_card_vision, extract_speech_fields, transcribe_audio
from rules_engine import cross_check_card_vs_speech, load_task_pack, validate_visit

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

VISITS_DIR = Path("/tmp/ashchecker_visits") if os.getenv("VERCEL") else (BASE_DIR / "data" / "visits")
VISITS_DIR.mkdir(parents=True, exist_ok=True)
DEFAULT_DB_PATH = VISITS_DIR / "visits.db"
DB_PATH = DEFAULT_DB_PATH

app = FastAPI(
    title="AshChecker API",
    description="All-Groq ASHA Immunization Home-Visit Documentation & Verification Backend",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _use_postgres() -> bool:
    return bool(os.getenv("DATABASE_URL")) and DB_PATH == DEFAULT_DB_PATH


_PG_CONN = None


def _pg_connect():
    global _PG_CONN
    import psycopg

    if _PG_CONN is not None and not _PG_CONN.closed:
        try:
            with _PG_CONN.cursor() as cur:
                cur.execute("SELECT 1")
            return _PG_CONN
        except Exception:
            try:
                _PG_CONN.close()
            except Exception:
                pass
            _PG_CONN = None

    _PG_CONN = psycopg.connect(os.environ["DATABASE_URL"])
    return _PG_CONN


def _init_db() -> None:
    if _use_postgres():
        conn = _pg_connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS visits (
                    visit_id TEXT PRIMARY KEY,
                    asha_id TEXT,
                    current_state TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    signed_off BOOLEAN DEFAULT FALSE,
                    data JSONB NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS visit_media (
                    visit_id TEXT NOT NULL,
                    media_key TEXT NOT NULL,
                    content_type TEXT,
                    data_b64 TEXT NOT NULL,
                    PRIMARY KEY (visit_id, media_key)
                )
                """
            )
        conn.commit()
        return

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS visits (
                visit_id TEXT PRIMARY KEY,
                asha_id TEXT,
                current_state TEXT,
                created_at TEXT,
                updated_at TEXT,
                signed_off INTEGER DEFAULT 0
            )
            """
        )
        conn.commit()


_init_db()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _visit_json_path(visit_id: str) -> Path:
    return VISITS_DIR / f"{visit_id}.json"


def _visit_media_dir(visit_id: str) -> Path:
    p = VISITS_DIR / f"{visit_id}_media"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _append_audit(visit: dict[str, Any], action: str, detail: str) -> None:
    trail = visit.setdefault("audit_trail", [])
    trail.append(
        {
            "seq": len(trail) + 1,
            "timestamp": _now_iso(),
            "action": action,
            "detail": detail,
        }
    )


def _append_timeline(visit: dict[str, Any], state: str, note: str) -> None:
    timeline = visit.setdefault("timeline", [])
    timeline.append(
        {
            "timestamp": _now_iso(),
            "state": state,
            "note": note,
        }
    )


def _save_visit(visit: dict[str, Any]) -> dict[str, Any]:
    visit["updated_at"] = _now_iso()
    if _use_postgres():
        payload_str = json.dumps(visit, ensure_ascii=False)
        conn = _pg_connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO visits (visit_id, asha_id, current_state, created_at, updated_at, signed_off, data)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT(visit_id) DO UPDATE SET
                    asha_id=EXCLUDED.asha_id,
                    current_state=EXCLUDED.current_state,
                    updated_at=EXCLUDED.updated_at,
                    signed_off=EXCLUDED.signed_off,
                    data=EXCLUDED.data
                """,
                (
                    visit["visit_id"],
                    visit.get("asha_id"),
                    visit.get("current_state"),
                    visit.get("created_at"),
                    visit.get("updated_at"),
                    bool(visit.get("signed_off")),
                    payload_str,
                ),
            )
        conn.commit()
        return visit

    _visit_json_path(visit["visit_id"]).write_text(
        json.dumps(visit, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO visits (visit_id, asha_id, current_state, created_at, updated_at, signed_off)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(visit_id) DO UPDATE SET
                asha_id=excluded.asha_id,
                current_state=excluded.current_state,
                updated_at=excluded.updated_at,
                signed_off=excluded.signed_off
            """,
            (
                visit["visit_id"],
                visit.get("asha_id"),
                visit.get("current_state"),
                visit.get("created_at"),
                visit.get("updated_at"),
                1 if visit.get("signed_off") else 0,
            ),
        )
        conn.commit()
    return visit


def _load_visit(visit_id: str) -> dict[str, Any]:
    if _use_postgres():
        conn = _pg_connect()
        with conn.cursor() as cur:
            cur.execute("SELECT data FROM visits WHERE visit_id = %s", (visit_id,))
            row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Visit '{visit_id}' not found.")
        return row[0] if isinstance(row[0], dict) else json.loads(row[0])

    path = _visit_json_path(visit_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Visit '{visit_id}' not found.")
    return json.loads(path.read_text(encoding="utf-8"))


def _merge_field(
    visit: dict[str, Any],
    key: str,
    value: Any,
    source: str,
    confidence: float = 1.0,
    status: str = "extracted_unconfirmed",
    evidence_link: str | None = None,
    bbox: Any = None,
) -> None:
    fields = visit.setdefault("fields", {})
    existing = fields.get(key)
    # Do not overwrite a confirmed value with an empty/unconfirmed extraction
    if isinstance(existing, dict) and existing.get("status") == "confirmed" and status != "confirmed":
        return
    fields[key] = {
        "value": value,
        "source": source,
        "confidence": confidence,
        "status": status,
        "evidence_link": evidence_link,
        "bbox": bbox,
    }


# --- Pydantic Request Models ---


class CreateVisitRequest(BaseModel):
    asha_id: str = "ASHA-001"
    household_id: str = "HH-001"
    language: str = "English/Code-mixed"
    consent_given: bool = True
    visit_date: str | None = None


class UpdateStateRequest(BaseModel):
    state: str
    note: str = ""


class UpdateFieldsRequest(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)
    vaccines: list[dict[str, Any]] | None = None


class SpeechTextRequest(BaseModel):
    transcript: str
    source_step: str = "beneficiary_id"


class AuthorityCheckRequest(BaseModel):
    text: str
    use_llm: bool = True


class SignoffRequest(BaseModel):
    signed_off: bool = True
    asha_note: str = ""


# --- Endpoints ---


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "AshChecker API",
        "database": "postgres" if _use_postgres() else "sqlite",
        "storage": str(VISITS_DIR),
    }


@app.get("/api/task-pack")
def get_task_pack() -> dict[str, Any]:
    return load_task_pack()


@app.get("/api/visits")
def list_visits() -> dict[str, Any]:
    if _use_postgres():
        conn = _pg_connect()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT visit_id, asha_id, current_state, created_at, updated_at, signed_off FROM visits ORDER BY updated_at DESC"
            )
            rows = cur.fetchall()
        return {
            "visits": [
                {
                    "visit_id": r[0],
                    "asha_id": r[1],
                    "current_state": r[2],
                    "created_at": r[3],
                    "updated_at": r[4],
                    "signed_off": bool(r[5]),
                }
                for r in rows
            ]
        }

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT visit_id, asha_id, current_state, created_at, updated_at, signed_off FROM visits ORDER BY updated_at DESC"
        ).fetchall()
    return {"visits": [dict(r) for r in rows]}


@app.post("/api/visits")
def create_visit(req: CreateVisitRequest) -> dict[str, Any]:
    visit_id = f"visit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    v_date = req.visit_date or date.today().isoformat()
    visit: dict[str, Any] = {
        "visit_id": visit_id,
        "asha_id": req.asha_id,
        "household_id": req.household_id,
        "language": req.language,
        "consent_given": req.consent_given,
        "current_state": "visit_start",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "signed_off": False,
        "fields": {
            "visit_date": {
                "value": v_date,
                "source": "visit_start",
                "confidence": 1.0,
                "status": "confirmed",
                "evidence_link": "visit_start",
                "bbox": None,
            },
            "child_name": {
                "value": None,
                "source": "pending",
                "confidence": 0.0,
                "status": "missing",
                "evidence_link": None,
                "bbox": None,
            },
            "dob": {
                "value": None,
                "source": "pending",
                "confidence": 0.0,
                "status": "missing",
                "evidence_link": None,
                "bbox": None,
            },
            "mother_name": {
                "value": None,
                "source": "pending",
                "confidence": 0.0,
                "status": "missing",
                "evidence_link": None,
                "bbox": None,
            },
        },
        "vaccines": [],
        "card_extraction": {},
        "speech_extraction": {},
        "transcripts": [],
        "card_image_path": None,
        "validation_report": None,
        "escalations": [],
        "timeline": [],
        "audit_trail": [],
        "dossier_paths": None,
    }
    _append_timeline(visit, "visit_start", f"Visit initialized by {req.asha_id} (Household {req.household_id}, Lang: {req.language})")
    _append_audit(visit, "visit_created", f"Created visit {visit_id} with visit_date={v_date}, consent={req.consent_given}")
    return _save_visit(visit)


@app.get("/api/visits/{visit_id}")
def get_visit(visit_id: str) -> dict[str, Any]:
    return _load_visit(visit_id)


@app.patch("/api/visits/{visit_id}/state")
def update_state(visit_id: str, req: UpdateStateRequest) -> dict[str, Any]:
    pack = load_task_pack()
    valid_states = {s["id"] for s in pack.get("workflow_states", [])}
    if valid_states and req.state not in valid_states:
        raise HTTPException(status_code=400, detail=f"Invalid workflow state: {req.state}")
    visit = _load_visit(visit_id)
    prev = visit.get("current_state")
    visit["current_state"] = req.state
    _append_timeline(visit, req.state, req.note or f"Transitioned from {prev} to {req.state}")
    _append_audit(visit, "state_changed", f"{prev} -> {req.state} ({req.note})")
    return _save_visit(visit)


@app.patch("/api/visits/{visit_id}/fields")
def update_fields(visit_id: str, req: UpdateFieldsRequest) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    fields = visit.setdefault("fields", {})
    for key, val in req.fields.items():
        if isinstance(val, dict):
            existing = fields.get(key) if isinstance(fields.get(key), dict) else {}
            merged = {**existing, **val}
            fields[key] = merged
        else:
            fields[key] = {
                "value": val,
                "source": "asha_manual",
                "confidence": 1.0,
                "status": "confirmed" if val not in (None, "") else "missing",
                "evidence_link": "asha_manual",
                "bbox": None,
            }
        _append_audit(visit, "field_updated", f"Updated '{key}' -> {fields[key].get('value')} ({fields[key].get('status')})")

    if req.vaccines is not None:
        visit["vaccines"] = req.vaccines
        _append_audit(visit, "vaccines_updated", f"Updated {len(req.vaccines)} vaccine entries")

    if visit.get("cross_check_report") is not None:
        visit["cross_check_report"] = cross_check_card_vs_speech(visit)

    return _save_visit(visit)


@app.post("/api/visits/{visit_id}/transcribe")
async def transcribe_visit_audio(
    visit_id: str,
    file: UploadFile = File(...),
    source_step: str = Form("beneficiary_id"),
) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    media_dir = _visit_media_dir(visit_id)
    suffix = Path(file.filename or "audio.webm").suffix or ".webm"
    audio_path = media_dir / f"audio_{uuid.uuid4().hex[:8]}{suffix}"
    audio_path.write_bytes(await file.read())

    try:
        stt_result = transcribe_audio(audio_path)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Groq STT failed: {exc}") from exc

    transcript_text = stt_result.get("transcript", "")
    visit.setdefault("transcripts", []).append(
        {
            "timestamp": _now_iso(),
            "step": source_step,
            "audio_file": audio_path.name,
            **stt_result,
        }
    )
    _append_audit(visit, "audio_transcribed", f"Transcribed {audio_path.name} ({len(transcript_text)} chars)")

    speech_result = None
    guard_result = None
    if transcript_text:
        guard_result = check_authority_guard(transcript_text)
        if guard_result.get("escalate"):
            visit.setdefault("escalations", []).append(
                {
                    "timestamp": _now_iso(),
                    "text": transcript_text,
                    **guard_result,
                }
            )
            _append_audit(visit, "authority_guard_triggered", guard_result.get("reason") or "Clinical escalation")

        try:
            speech_result = extract_speech_fields(transcript_text)
            visit["speech_extraction"] = speech_result
            for k in ["child_name", "dob", "mother_name", "household_details", "reported_symptoms", "referral_note"]:
                f_obj = speech_result.get(k)
                if isinstance(f_obj, dict) and f_obj.get("value"):
                    _merge_field(
                        visit,
                        k,
                        f_obj["value"],
                        source="speech_extraction",
                        confidence=f_obj.get("confidence", 0.0),
                        status=f_obj.get("status", "extracted_unconfirmed"),
                        evidence_link=f_obj.get("span") or f"audio:{audio_path.name}",
                    )
            _append_audit(visit, "speech_fields_extracted", "Extracted structured fields from audio transcript")
        except Exception as exc:
            _append_audit(visit, "speech_extraction_error", str(exc))

    saved = _save_visit(visit)
    return {
        "visit": saved,
        "transcription": stt_result,
        "speech_extraction": speech_result,
        "authority_guard": guard_result,
    }


@app.post("/api/visits/{visit_id}/extract-speech")
def extract_visit_speech(visit_id: str, req: SpeechTextRequest) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    guard_result = check_authority_guard(req.transcript)
    if guard_result.get("escalate"):
        visit.setdefault("escalations", []).append(
            {
                "timestamp": _now_iso(),
                "text": req.transcript,
                **guard_result,
            }
        )
        _append_audit(visit, "authority_guard_triggered", guard_result.get("reason") or "Clinical escalation")

    try:
        speech_result = extract_speech_fields(req.transcript)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Groq speech extraction failed: {exc}") from exc

    visit["speech_extraction"] = speech_result
    visit.setdefault("transcripts", []).append(
        {
            "timestamp": _now_iso(),
            "step": req.source_step,
            "transcript": req.transcript,
            "segments": [],
        }
    )

    for k in ["child_name", "dob", "mother_name", "household_details", "reported_symptoms", "referral_note"]:
        f_obj = speech_result.get(k)
        if isinstance(f_obj, dict) and f_obj.get("value"):
            _merge_field(
                visit,
                k,
                f_obj["value"],
                source="speech_extraction",
                confidence=f_obj.get("confidence", 0.0),
                status=f_obj.get("status", "extracted_unconfirmed"),
                evidence_link=f_obj.get("span") or f"text:{req.source_step}",
            )

    _append_audit(visit, "speech_fields_extracted", f"Extracted speech fields from {req.source_step}")
    saved = _save_visit(visit)
    return {
        "visit": saved,
        "speech_extraction": speech_result,
        "authority_guard": guard_result,
    }


@app.post("/api/visits/{visit_id}/extract-card")
async def extract_visit_card(visit_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    media_dir = _visit_media_dir(visit_id)
    suffix = Path(file.filename or "card.jpg").suffix or ".jpg"
    image_path = media_dir / f"card_{uuid.uuid4().hex[:8]}{suffix}"
    raw_bytes = await file.read()
    image_path.write_bytes(raw_bytes)
    visit["card_image_path"] = str(image_path)

    if _use_postgres():
        ctype = file.content_type or mimetypes.guess_type(str(image_path))[0] or "image/jpeg"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        conn = _pg_connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO visit_media (visit_id, media_key, content_type, data_b64)
                VALUES (%s, 'card_image', %s, %s)
                ON CONFLICT(visit_id, media_key) DO UPDATE SET
                    content_type=EXCLUDED.content_type,
                    data_b64=EXCLUDED.data_b64
                """,
                (visit_id, ctype, b64),
            )
        conn.commit()

    try:
        card_result = extract_card_vision(image_path)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Groq vision extraction failed: {exc}") from exc

    visit["card_extraction"] = card_result
    for k in ["child_name", "dob", "mother_name"]:
        f_obj = card_result.get(k)
        if isinstance(f_obj, dict):
            _merge_field(
                visit,
                k,
                f_obj.get("value"),
                source="card_vision",
                confidence=f_obj.get("confidence", 0.0),
                status=f_obj.get("status", "unreadable"),
                evidence_link=f"card:{image_path.name}",
                bbox=f_obj.get("bbox"),
            )

    visit["vaccines"] = card_result.get("vaccines", [])
    _append_audit(
        visit,
        "card_vision_extracted",
        f"Extracted card fields and {len(visit['vaccines'])} vaccine rows from {image_path.name}",
    )
    saved = _save_visit(visit)
    return {"visit": saved, "card_extraction": card_result}


@app.get("/api/visits/{visit_id}/card-image")
def get_card_image(visit_id: str) -> Response:
    visit = _load_visit(visit_id)
    img_path = visit.get("card_image_path")
    if img_path and Path(img_path).exists():
        return FileResponse(img_path)
    if _use_postgres():
        conn = _pg_connect()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT content_type, data_b64 FROM visit_media WHERE visit_id = %s AND media_key = 'card_image'",
                (visit_id,),
            )
            row = cur.fetchone()
        if row:
            return Response(content=base64.b64decode(row[1]), media_type=row[0] or "image/jpeg")
    raise HTTPException(status_code=404, detail="No card image uploaded for this visit.")


@app.post("/api/visits/{visit_id}/cross-check")
def cross_check_visit_endpoint(visit_id: str) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    report = cross_check_card_vs_speech(visit)
    visit["cross_check_report"] = report
    _append_audit(
        visit,
        "cross_check_run",
        f"Cross-check: {report['matched_ready_count']} matched-ready, {report['manual_required_count']} manual required",
    )
    saved = _save_visit(visit)
    return {"visit": saved, "cross_check_report": report}


@app.post("/api/visits/{visit_id}/confirm-matched")
def confirm_matched_endpoint(visit_id: str) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    report = cross_check_card_vs_speech(visit)
    confirmed_keys: list[str] = []
    fields = visit.setdefault("fields", {})
    for key in report.get("bulk_confirmable_fields", []):
        if isinstance(fields.get(key), dict):
            fields[key]["status"] = "confirmed"
            confirmed_keys.append(key)
    if confirmed_keys:
        _append_audit(
            visit,
            "bulk_confirm_matched",
            f"Confirmed exact high-confidence non-date matches: {', '.join(confirmed_keys)}",
        )
    updated_report = cross_check_card_vs_speech(visit)
    visit["cross_check_report"] = updated_report
    saved = _save_visit(visit)
    return {"visit": saved, "confirmed_fields": confirmed_keys, "cross_check_report": updated_report}


@app.post("/api/visits/{visit_id}/validate")
def validate_visit_endpoint(visit_id: str) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    report = validate_visit(visit)
    visit["validation_report"] = report
    _append_audit(
        visit,
        "validation_run",
        f"Validation completed: passed={report['passed']}, errors={report['error_count']}, warnings={report['warning_count']}",
    )
    saved = _save_visit(visit)
    return {"visit": saved, "validation_report": report}


@app.post("/api/visits/{visit_id}/authority-check")
def authority_check_endpoint(visit_id: str, req: AuthorityCheckRequest) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    result = check_authority_guard(req.text, use_llm=req.use_llm)
    if result.get("escalate"):
        existing_texts = {str(e.get("text", "")).strip() for e in visit.get("escalations", [])}
        if req.text.strip() not in existing_texts:
            visit.setdefault("escalations", []).append(
                {
                    "timestamp": _now_iso(),
                    "text": req.text,
                    "evidence_link": "manual_query",
                    **result,
                }
            )
            _append_audit(visit, "authority_guard_triggered", result.get("reason") or "Clinical escalation")
    else:
        _append_audit(visit, "authority_guard_clear", "No clinical boundary violation detected")
    saved = _save_visit(visit)
    return {"visit": saved, "authority_guard": result}


@app.post("/api/visits/{visit_id}/escalation-scan")
def escalation_scan_endpoint(visit_id: str) -> dict[str, Any]:
    """Scan all recorded transcripts, symptoms, and referral notes for clinical authority boundaries."""
    visit = _load_visit(visit_id)
    existing_texts = {str(e.get("text", "")).strip() for e in visit.get("escalations", [])}
    candidates: list[tuple[str, str]] = []

    for idx, tr in enumerate(visit.get("transcripts", [])):
        txt = (tr.get("transcript") or "").strip() if isinstance(tr, dict) else ""
        if txt:
            ev = tr.get("audio_path") or f"transcript[{idx}] ({tr.get('source_step', 'speech')})"
            candidates.append((txt, ev))

    fields = visit.get("fields", {})
    for key in ("reported_symptoms", "referral_note", "household_notes"):
        obj = fields.get(key)
        val = obj.get("value") if isinstance(obj, dict) else obj
        if val and str(val).strip():
            ev = (obj.get("evidence_link") if isinstance(obj, dict) else None) or f"field:{key}"
            candidates.append((str(val).strip(), ev))

    newly_flagged: list[dict[str, Any]] = []
    for text, evidence in candidates:
        if text in existing_texts:
            continue
        res = check_authority_guard(text, use_llm=True)
        if res.get("escalate"):
            entry = {
                "timestamp": _now_iso(),
                "text": text,
                "evidence_link": evidence,
                **res,
            }
            visit.setdefault("escalations", []).append(entry)
            existing_texts.add(text)
            newly_flagged.append(entry)
            _append_audit(visit, "authority_guard_triggered", f"[{evidence}] {res.get('reason') or 'Clinical escalation'}")

    if not newly_flagged:
        _append_audit(visit, "escalation_scan_complete", f"Scanned {len(candidates)} visit items; no new escalations")
    saved = _save_visit(visit)
    return {
        "visit": saved,
        "scanned_count": len(candidates),
        "newly_flagged": newly_flagged,
        "total_escalations": len(saved.get("escalations", [])),
    }


@app.post("/api/transcribe")
async def transcribe_standalone(
    file: UploadFile = File(...),
    visit_id: str | None = Form(None),
    source_step: str = Form("beneficiary_id"),
) -> dict[str, Any]:
    """Transcribe audio via Whisper; if visit_id is provided, attach to that visit."""
    if visit_id:
        return await transcribe_visit_audio(visit_id=visit_id, file=file, source_step=source_step)
    tmp_dir = VISITS_DIR / "_tmp_audio"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "audio.webm").suffix or ".webm"
    audio_path = tmp_dir / f"audio_{uuid.uuid4().hex[:8]}{suffix}"
    audio_path.write_bytes(await file.read())
    try:
        stt_result = transcribe_audio(audio_path)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Groq STT failed: {exc}") from exc
    guard_result = check_authority_guard(stt_result.get("transcript", "")) if stt_result.get("transcript") else None
    return {"transcription": stt_result, "authority_guard": guard_result}


@app.post("/api/authority-check")
def authority_check_standalone(req: AuthorityCheckRequest, visit_id: str | None = None) -> dict[str, Any]:
    """Check text against clinical authority boundaries; optionally attach to visit_id."""
    if visit_id:
        return authority_check_endpoint(visit_id=visit_id, req=req)
    return {"authority_guard": check_authority_guard(req.text, use_llm=req.use_llm)}


@app.post("/api/visits/{visit_id}/dossier")
def generate_visit_dossier(visit_id: str, req: SignoffRequest) -> dict[str, Any]:
    visit = _load_visit(visit_id)
    visit["signed_off"] = req.signed_off
    if req.signed_off:
        visit["signed_off_at"] = _now_iso()
    if req.asha_note:
        visit["asha_note"] = req.asha_note
        _append_audit(visit, "asha_signoff_note", req.asha_note)
    if not visit.get("validation_report"):
        visit["validation_report"] = validate_visit(visit)
    if req.signed_off:
        visit["current_state"] = "dossier_signoff"
        _append_timeline(visit, "dossier_signoff", "Dossier signed off and generated")
    _append_audit(visit, "dossier_generated", "Generated JSON and PDF AshChecker Review Dossier")
    paths = generate_dossier(visit, VISITS_DIR)
    visit["dossier_paths"] = paths
    saved = _save_visit(visit)
    return {"visit": saved, "dossier_paths": paths}


@app.get("/api/visits/{visit_id}/dossier/json")
def download_dossier_json(visit_id: str) -> FileResponse:
    visit = _load_visit(visit_id)
    json_path = VISITS_DIR / f"{visit_id}_dossier.json"
    if not json_path.exists():
        generate_dossier(visit, VISITS_DIR)
    return FileResponse(json_path, media_type="application/json", filename=f"{visit_id}_dossier.json")


@app.get("/api/visits/{visit_id}/dossier/pdf")
def download_dossier_pdf(visit_id: str) -> FileResponse:
    visit = _load_visit(visit_id)
    pdf_path = VISITS_DIR / f"{visit_id}_dossier.pdf"
    if not pdf_path.exists():
        generate_dossier(visit, VISITS_DIR)
    return FileResponse(pdf_path, media_type="application/pdf", filename=f"{visit_id}_dossier.pdf")
