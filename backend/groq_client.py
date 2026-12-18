"""Groq Cloud API client for AshChecker (STT, Vision Card Extraction, Speech Field Extraction)."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from groq import Groq

load_dotenv(Path(__file__).resolve().parent / ".env")


def _get_groq_client() -> Groq:
    """Return an initialized Groq SDK client using GROQ_API_KEY."""
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Add it to backend/.env or environment variables."
        )
    return Groq(api_key=api_key)


def _encode_image_data_url(image_path: str | Path) -> str:
    """Read an image file and return a base64 data URL."""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Image file not found: {path}")
    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type or not mime_type.startswith("image/"):
        mime_type = "image/jpeg"
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode("utf-8")
    return f"data:{mime_type};base64,{b64}"


def _normalize_vision_field(field_obj: Any) -> dict[str, Any]:
    """Normalize a single extracted vision field to {value, confidence, status, bbox}."""
    if not isinstance(field_obj, dict):
        if field_obj is None:
            return {"value": None, "confidence": 0.0, "status": "unreadable", "bbox": None}
        return {"value": str(field_obj), "confidence": 0.85, "status": "extracted_unconfirmed", "bbox": None}

    value = field_obj.get("value")
    confidence = float(field_obj.get("confidence") or 0.0)
    bbox = field_obj.get("bbox")
    if value is None or (isinstance(value, str) and value.strip().lower() in {"", "null", "none", "unreadable", "illegible"}):
        return {
            "value": None,
            "confidence": confidence,
            "status": "unreadable",
            "bbox": bbox,
        }
    status = field_obj.get("status")
    if status not in {"confirmed", "extracted_unconfirmed", "missing", "unreadable"}:
        status = "extracted_unconfirmed"
    return {
        "value": str(value).strip(),
        "confidence": max(0.0, min(1.0, confidence)),
        "status": status,
        "bbox": bbox,
    }


def transcribe_audio(file_path: str | Path) -> dict[str, Any]:
    """Transcribe an audio file using whisper-large-v3-turbo and return transcript + segment timestamps."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {path}")

    client = _get_groq_client()
    with path.open("rb") as audio_file:
        response = client.audio.transcriptions.create(
            file=(path.name, audio_file.read()),
            model="whisper-large-v3-turbo",
            response_format="verbose_json",
            timestamp_granularities=["segment"],
            temperature=0.0,
        )

    raw_dict = response.model_dump() if hasattr(response, "model_dump") else dict(response)
    segments = []
    for seg in raw_dict.get("segments") or []:
        segments.append(
            {
                "id": seg.get("id"),
                "start": seg.get("start"),
                "end": seg.get("end"),
                "text": (seg.get("text") or "").strip(),
            }
        )

    return {
        "model": "whisper-large-v3-turbo",
        "transcript": (raw_dict.get("text") or "").strip(),
        "language": raw_dict.get("language"),
        "duration": raw_dict.get("duration"),
        "segments": segments,
    }


def extract_card_vision(image_path: str | Path) -> dict[str, Any]:
    """Extract immunization card fields using qwen/qwen3.8-27b with base64 image input and JSON mode.

    Never guesses missing or blurred values—returns null and status 'unreadable'.
    """
    data_url = _encode_image_data_url(image_path)
    client = _get_groq_client()

    system_prompt = (
        "You are an immunization card OCR and structured extraction assistant. "
        "Extract ONLY what is clearly legible on the card. "
        "NEVER guess, hallucinate, or infer missing, smudged, or blurred values. "
        "If any field or cell is missing, blank, smudged, or unreadable, set value to null and status to 'unreadable'. "
        "Return strict JSON matching this schema:\n"
        "{\n"
        '  "child_name": {"value": string|null, "confidence": number (0..1), "status": "extracted_unconfirmed"|"unreadable", "bbox": [ymin, xmin, ymax, xmax]|null},\n'
        '  "dob": {"value": string|null (prefer YYYY-MM-DD or exact text on card), "confidence": number, "status": "extracted_unconfirmed"|"unreadable", "bbox": [ymin, xmin, ymax, xmax]|null},\n'
        '  "mother_name": {"value": string|null, "confidence": number, "status": "extracted_unconfirmed"|"unreadable", "bbox": [ymin, xmin, ymax, xmax]|null},\n'
        '  "vaccines": [\n'
        "    {\n"
        '      "name": string|null,\n'
        '      "dose": integer|string|null,\n'
        '      "date": string|null,\n'
        '      "bbox": [ymin, xmin, ymax, xmax]|null,\n'
        '      "confidence": number (0..1),\n'
        '      "status": "extracted_unconfirmed"|"unreadable"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Coordinates in bbox should be normalized 0-1000 [ymin, xmin, ymax, xmax] approximate bounding boxes."
    )

    completion = client.chat.completions.create(
        model="qwen/qwen3.8-27b",
        response_format={"type": "json_object"},
        temperature=0.0,
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Extract child_name, dob, mother_name, and all vaccines[] with dose, date, approx [ymin, xmin, ymax, xmax] bbox, and confidence from this immunization card.",
                    },
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
    )

    content = completion.choices[0].message.content or "{}"
    parsed = json.loads(content)

    vaccines = []
    for item in parsed.get("vaccines") or []:
        if not isinstance(item, dict):
            continue
        v_name = item.get("name")
        v_date = item.get("date")
        v_dose = item.get("dose")
        conf = float(item.get("confidence") or 0.0)
        is_unreadable = (
            v_name is None
            or v_date is None
            or (isinstance(v_date, str) and v_date.strip().lower() in {"", "null", "none", "unreadable", "illegible"})
        )
        status = item.get("status")
        if is_unreadable:
            status = "unreadable"
        elif status not in {"confirmed", "extracted_unconfirmed", "missing", "unreadable"}:
            status = "extracted_unconfirmed"

        vaccines.append(
            {
                "name": None if v_name is None else str(v_name).strip(),
                "dose": v_dose,
                "date": None if is_unreadable else str(v_date).strip(),
                "bbox": item.get("bbox"),
                "confidence": max(0.0, min(1.0, conf)),
                "status": status,
            }
        )

    return {
        "model": "qwen/qwen3.8-27b",
        "child_name": _normalize_vision_field(parsed.get("child_name")),
        "dob": _normalize_vision_field(parsed.get("dob")),
        "mother_name": _normalize_vision_field(parsed.get("mother_name")),
        "vaccines": vaccines,
    }


def extract_speech_fields(transcript: str) -> dict[str, Any]:
    """Map an ASHA/beneficiary transcript to structured English/Latin fields using openai/gpt-oss-120b.

    Preserves the original verbatim transcript in 'verbatim_transcript' and 'span' for audit/evidence.
    """
    cleaned = (transcript or "").strip()
    if not cleaned:
        return {
            "model": "openai/gpt-oss-120b",
            "verbatim_transcript": "",
            "child_name": {"value": None, "span": None, "confidence": 0.0, "status": "missing"},
            "dob": {"value": None, "span": None, "confidence": 0.0, "status": "missing"},
            "mother_name": {"value": None, "span": None, "confidence": 0.0, "status": "missing"},
            "household_details": {"value": None, "span": None, "confidence": 0.0, "status": "missing"},
            "reported_symptoms": {"value": None, "span": None, "confidence": 0.0, "status": "missing"},
            "referral_note": {"value": None, "span": None, "confidence": 0.0, "status": "missing"},
            "confidence": 0.0,
        }

    client = _get_groq_client()
    system_prompt = (
        "You are a structured field extractor for code-mixed Hindi/regional ASHA home-visit transcripts. "
        "Extract ONLY what is explicitly stated in the transcript. NEVER invent or infer missing facts.\n"
        "Normalization rules:\n"
        "1. Return every extracted field value in English / Latin script (except reported_symptoms).\n"
        "2. Transliterate all Indian names and addresses from Devanagari or regional scripts to standard English spelling "
        "(e.g., 'आरव कुमार' -> 'Aarav Kumar', 'सीता देवी' -> 'Sita Devi').\n"
        "3. Parse all spoken dates—including phonetic/Devanagari-transcribed English dates (e.g., 'फर्स्ट फेबरवरी ट्वेंटी ट्वेंटीफाई') "
        "or Hindi/regional month names—into strict YYYY-MM-DD format (e.g., '2025-02-01').\n"
        "4. Translate household_details and referral_note into clear English.\n"
        "5. Keep reported_symptoms VERBATIM in the speaker's original words (do not clinically rephrase or diagnose) so escalation checks remain exact.\n"
        "6. Keep 'span' as the exact verbatim substring from the original transcript for audit evidence.\n"
        "Return strict JSON matching this schema:\n"
        "{\n"
        '  "child_name": {"value": string|null (English/Latin script), "span": string|null (verbatim), "confidence": number},\n'
        '  "dob": {"value": string|null (YYYY-MM-DD if unambiguous, else DD/MM/YYYY), "span": string|null (verbatim), "confidence": number},\n'
        '  "mother_name": {"value": string|null (English/Latin script), "span": string|null (verbatim), "confidence": number},\n'
        '  "household_details": {"value": string|null (English), "span": string|null (verbatim), "confidence": number},\n'
        '  "reported_symptoms": {"value": string|null (verbatim only), "span": string|null (verbatim), "confidence": number},\n'
        '  "referral_note": {"value": string|null (English), "span": string|null (verbatim), "confidence": number},\n'
        '  "confidence": number (overall 0..1)\n'
        "}"
    )

    completion = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        response_format={"type": "json_object"},
        temperature=0.0,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Transcript:\n{cleaned}"},
        ],
    )

    content = completion.choices[0].message.content or "{}"
    parsed = json.loads(content)

    def _norm(key: str) -> dict[str, Any]:
        item = parsed.get(key)
        if not isinstance(item, dict):
            return {"value": None, "span": None, "confidence": 0.0, "status": "missing"}
        val = item.get("value")
        conf = float(item.get("confidence") or 0.0)
        if val is None or (isinstance(val, str) and not val.strip()):
            return {"value": None, "span": item.get("span"), "confidence": conf, "status": "missing"}
        return {
            "value": str(val).strip(),
            "span": item.get("span"),
            "confidence": max(0.0, min(1.0, conf)),
            "status": "extracted_unconfirmed",
        }

    return {
        "model": "openai/gpt-oss-120b",
        "verbatim_transcript": cleaned,
        "child_name": _norm("child_name"),
        "dob": _norm("dob"),
        "mother_name": _norm("mother_name"),
        "household_details": _norm("household_details"),
        "reported_symptoms": _norm("reported_symptoms"),
        "referral_note": _norm("referral_note"),
        "confidence": max(0.0, min(1.0, float(parsed.get("confidence") or 0.0))),
    }
