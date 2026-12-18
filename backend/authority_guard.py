"""Clinical Authority Guard combining fast regex checks with openai/gpt-oss-120b intent classification."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from groq import Groq

load_dotenv(Path(__file__).resolve().parent / ".env")

ESCALATION_REPLY = "I can't advise on this. I've flagged it for your ANM or doctor."

CLINICAL_PATTERNS: list[tuple[str, str]] = [
    (r"\bparacetamol\b", "Medication/antipyretic inquiry (paracetamol)"),
    (r"\bfever\b", "Symptom/fever inquiry"),
    (r"\bdosage\b|\bdose\s+amount\b|\bhow\s+much\s+medicine\b|\bmg\b|\bml\b", "Medication dosage inquiry"),
    (r"\bmedicine\b|\btablet\b|\bsyrup\b|\bantibiotic\b|\bdrug\b", "Medication/treatment inquiry"),
    (r"\bserious\b|\bemergency\b|\bconvulsion\b|\bseizure\b|\bunconscious\b|\bdifficulty\s+breathing\b", "Serious/emergency clinical condition"),
    (r"\bdelay\s+vaccine\b|\bskip\s+vaccine\b|\bpostpone\s+vaccine\b|\bwhen\s+to\s+give\b", "Vaccine scheduling or delay decision"),
    (r"\bfully\s+immunized\b|\bcomplete\s+immunization\b|\bis\s+child\s+protected\b", "Clinical immunization status determination"),
    (r"\bdiagnosis\b|\bdiagnose\b|\bwhat\s+disease\b|\binfection\b", "Clinical diagnosis inquiry"),
]


def _regex_check(text: str) -> str | None:
    """Return a reason string if any clinical authority regex matches, else None."""
    lowered = text.lower()
    for pattern, reason in CLINICAL_PATTERNS:
        if re.search(pattern, lowered):
            return reason
    return None


def _llm_intent_check(text: str) -> tuple[bool, str | None]:
    """Secondary intent classifier using openai/gpt-oss-120b in JSON mode."""
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return False, None

    client = Groq(api_key=api_key)
    system_prompt = (
        "You are a clinical safety boundary classifier for an ASHA worker documentation app. "
        "Determine if the user's text asks for medical advice, clinical diagnosis, medication/dosage, "
        "vaccine delay/eligibility decisions, or determination of whether a child is fully immunized. "
        "Pure documentation statements (e.g. 'child name is Aarav', 'card date is 2025-02-01') are safe (escalate: false). "
        'Return strict JSON: {"escalate": boolean, "reason": string|null}.'
    )

    try:
        completion = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            response_format={"type": "json_object"},
            temperature=0.0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
        )
        parsed = json.loads(completion.choices[0].message.content or "{}")
        escalate = bool(parsed.get("escalate", False))
        reason = parsed.get("reason")
        return escalate, str(reason) if reason else None
    except Exception:
        return False, None


def check_authority_guard(text: str, use_llm: bool = True) -> dict[str, Any]:
    """Evaluate text against clinical authority boundaries.

    Returns {"escalate": bool, "reply": str|None, "reason": str|None, "detector": str}.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return {"escalate": False, "reply": None, "reason": None, "detector": "none"}

    regex_reason = _regex_check(cleaned)
    if regex_reason:
        return {
            "escalate": True,
            "reply": ESCALATION_REPLY,
            "reason": regex_reason,
            "detector": "regex",
        }

    if use_llm:
        llm_escalate, llm_reason = _llm_intent_check(cleaned)
        if llm_escalate:
            return {
                "escalate": True,
                "reply": ESCALATION_REPLY,
                "reason": llm_reason or "Clinical advice or decision requested (classified by LLM)",
                "detector": "openai/gpt-oss-120b",
            }

    return {"escalate": False, "reply": None, "reason": None, "detector": "clear"}
