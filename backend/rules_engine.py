"""Deterministic 12-rule validation engine for AshChecker."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

TASK_PACK_PATH = Path(__file__).resolve().parent / "task_pack.json"

DEFAULT_MANDATORY_FIELDS = ["child_name", "dob", "visit_date"]
DEFAULT_ALLOWED_VACCINES = [
    "BCG",
    "OPV",
    "HepB",
    "Pentavalent",
    "Rotavirus",
    "IPV",
    "Measles-Rubella",
    "DPT",
]
VALID_STATUSES = {"confirmed", "extracted_unconfirmed", "missing", "unreadable"}


def load_task_pack() -> dict[str, Any]:
    """Load task_pack.json configuration."""
    if TASK_PACK_PATH.exists():
        return json.loads(TASK_PACK_PATH.read_text(encoding="utf-8"))
    return {
        "mandatory_fields": DEFAULT_MANDATORY_FIELDS,
        "allowed_vaccines": DEFAULT_ALLOWED_VACCINES,
        "confidence_threshold": 0.8,
        "fuzzy_name_threshold": 82,
    }


def check_date_ambiguity(date_str: str | None) -> bool:
    """Return True if a slash/dash numeric date is ambiguous between DD/MM and MM/DD."""
    if not date_str or not isinstance(date_str, str):
        return False
    s = date_str.strip()
    # ISO YYYY-MM-DD is unambiguous
    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$", s):
        return False
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})$", s)
    if not m:
        return False
    first, second = int(m.group(1)), int(m.group(2))
    return 1 <= first <= 12 and 1 <= second <= 12 and first != second


def parse_date_safe(date_str: str | None) -> date | None:
    """Parse common date formats into a datetime.date, or return None."""
    if not date_str or not isinstance(date_str, str):
        return None
    s = date_str.strip()
    formats = [
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
        "%d-%m-%y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def normalize_date_iso(date_str: str | None) -> str | None:
    """Normalize a date string to YYYY-MM-DD if parseable, else return stripped string."""
    if not date_str or not isinstance(date_str, str):
        return None
    dt = parse_date_safe(date_str)
    if dt is not None:
        return dt.isoformat()
    return date_str.strip()


def normalize_name(name_str: str | None) -> str:
    """Lowercase, strip punctuation, and collapse whitespace for name comparison."""
    if not name_str or not isinstance(name_str, str):
        return ""
    cleaned = re.sub(r"[^\w\s]", " ", name_str.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _phonetic_latin_norm(norm_name: str) -> str:
    """Collapse common Indian transliteration vowel/consonant variants for fuzzy matching."""
    s = norm_name
    s = s.replace("ee", "i").replace("oo", "u").replace("aa", "a")
    s = s.replace("th", "t").replace("dh", "d").replace("ph", "f").replace("sh", "s")
    return s


def compute_name_similarity(name_a: str | None, name_b: str | None) -> float:
    """Return 0..100 similarity score using rapidfuzz token_sort_ratio / ratio."""
    a = normalize_name(name_a)
    b = normalize_name(name_b)
    if not a or not b:
        return 0.0
    direct = max(fuzz.token_sort_ratio(a, b), fuzz.ratio(a, b))
    phonetic = max(
        fuzz.token_sort_ratio(_phonetic_latin_norm(a), _phonetic_latin_norm(b)),
        fuzz.ratio(_phonetic_latin_norm(a), _phonetic_latin_norm(b)),
    )
    return float(max(direct, phonetic))


def _extract_field_value(field: Any) -> tuple[Any, float, str]:
    """Return (value, confidence, status) from a field dict or scalar."""
    if isinstance(field, dict):
        val = field.get("value")
        conf = float(field.get("confidence") if field.get("confidence") is not None else 1.0)
        status = field.get("status")
        if status not in VALID_STATUSES:
            status = "missing" if (val is None or str(val).strip() == "") else "extracted_unconfirmed"
        return val, conf, status
    if field is None or (isinstance(field, str) and not field.strip()):
        return None, 0.0, "missing"
    return field, 1.0, "confirmed"


def _make_issue(
    rule_id: str,
    rule_number: int,
    severity: str,
    field: str,
    message: str,
    card_value: Any = None,
    spoken_value: Any = None,
    expected: str | None = None,
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "rule_number": rule_number,
        "severity": severity,  # "error" | "warning" | "info"
        "field": field,
        "message": message,
        "card_value": card_value,
        "spoken_value": spoken_value,
        "expected": expected,
    }


def validate_visit(visit_data: dict[str, Any], task_pack: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run all 12 deterministic validation rules on a visit record.

    Returns a structured validation report with conflicts, issues, status_summary, and passed flag.
    """
    pack = task_pack or load_task_pack()
    mandatory_fields = pack.get("mandatory_fields", DEFAULT_MANDATORY_FIELDS)
    allowed_vaccines = pack.get("allowed_vaccines", DEFAULT_ALLOWED_VACCINES)
    allowed_lower = {v.lower(): v for v in allowed_vaccines}
    conf_threshold = float(pack.get("confidence_threshold", 0.8))
    fuzzy_threshold = float(pack.get("fuzzy_name_threshold", 85))

    fields = visit_data.get("fields", {})
    card_fields = visit_data.get("card_extraction", {})
    speech_fields = visit_data.get("speech_extraction", {})
    vaccines = visit_data.get("vaccines", [])
    if not vaccines and isinstance(card_fields.get("vaccines"), list):
        vaccines = card_fields.get("vaccines", [])

    issues: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    status_summary: dict[str, str] = {}

    # Track resolved field values
    resolved: dict[str, tuple[Any, float, str]] = {}
    for key in set(list(fields.keys()) + mandatory_fields + ["mother_name"]):
        resolved[key] = _extract_field_value(fields.get(key))
        status_summary[key] = resolved[key][2]

    # Rule 1: Mandatory fields check
    for mf in mandatory_fields:
        val, _, st = resolved.get(mf, (None, 0.0, "missing"))
        if val is None or str(val).strip() == "" or st in {"missing", "unreadable"}:
            issues.append(
                _make_issue(
                    "mandatory_fields",
                    1,
                    "error",
                    mf,
                    f"Mandatory field '{mf}' is {st}.",
                    expected="Non-empty confirmed value",
                )
            )

    visit_date_raw = resolved.get("visit_date", (None, 0.0, "missing"))[0]
    dob_raw = resolved.get("dob", (None, 0.0, "missing"))[0]
    visit_dt = parse_date_safe(str(visit_date_raw) if visit_date_raw else None)
    dob_dt = parse_date_safe(str(dob_raw) if dob_raw else None)

    # Rule 2: DOB <= visit_date
    if dob_dt and visit_dt and dob_dt > visit_dt:
        issues.append(
            _make_issue(
                "dob_lte_visit_date",
                2,
                "error",
                "dob",
                f"Date of birth ({dob_dt.isoformat()}) is after visit date ({visit_dt.isoformat()}).",
                card_value=str(dob_raw),
                expected=f"<= {visit_dt.isoformat()}",
            )
        )

    # Rule 8 (also checked on DOB & visit_date): DD/MM vs MM/DD date ambiguity
    for df_key, df_val in [("dob", dob_raw), ("visit_date", visit_date_raw)]:
        if isinstance(df_val, str) and check_date_ambiguity(df_val):
            issues.append(
                _make_issue(
                    "date_ambiguity_check",
                    8,
                    "warning",
                    df_key,
                    f"Date '{df_val}' in '{df_key}' is ambiguous between DD/MM and MM/DD.",
                    card_value=df_val,
                    expected="Unambiguous YYYY-MM-DD",
                )
            )

    # Rules 3, 4, 5, 8, 9, 10, 11, 12 on vaccines
    doses_by_vaccine: dict[str, list[tuple[int, date | None, str | None, int]]] = {}
    for idx, v in enumerate(vaccines):
        if not isinstance(v, dict):
            continue
        v_name = v.get("name")
        v_dose_raw = v.get("dose")
        v_date_raw = v.get("date")
        v_conf = float(v.get("confidence") if v.get("confidence") is not None else 1.0)
        v_status = v.get("status") or "extracted_unconfirmed"
        if v_status not in VALID_STATUSES:
            v_status = "extracted_unconfirmed"

        v_label = f"vaccines[{idx}] ({v_name or 'unknown'})"
        status_summary[v_label] = v_status

        # Rule 12: Unreadable vaccine fields
        if v_status == "unreadable" or not v_name or not v_date_raw:
            issues.append(
                _make_issue(
                    "unreadable_or_duplicate_vaccine",
                    12,
                    "error",
                    v_label,
                    f"Vaccine entry '{v_name or 'unknown'}' has unreadable or missing name/date.",
                    card_value=v_date_raw,
                )
            )

        # Rule 9: Vaccine name in allowed list
        if v_name and str(v_name).strip().lower() not in allowed_lower:
            issues.append(
                _make_issue(
                    "allowed_vaccine_list",
                    9,
                    "error",
                    v_label,
                    f"Vaccine '{v_name}' is not in the allowed vaccine list: {', '.join(allowed_vaccines)}.",
                    card_value=v_name,
                    expected=", ".join(allowed_vaccines),
                )
            )

        # Rule 10: Confidence gate (< 0.8 requires confirmation)
        if v_conf < conf_threshold and v_status != "confirmed":
            issues.append(
                _make_issue(
                    "confidence_gate",
                    10,
                    "warning",
                    v_label,
                    f"Vaccine '{v_name}' has low confidence ({v_conf:.2f} < {conf_threshold}) and requires confirmation.",
                    card_value=v_date_raw,
                )
            )

        # Rule 11: Status tracking
        if v_status == "extracted_unconfirmed":
            issues.append(
                _make_issue(
                    "status_tracking",
                    11,
                    "warning",
                    v_label,
                    f"Vaccine '{v_name}' is extracted_unconfirmed and awaiting ASHA verification.",
                    card_value=v_date_raw,
                )
            )

        # Rule 8: Date ambiguity on vaccine date
        if isinstance(v_date_raw, str) and check_date_ambiguity(v_date_raw):
            issues.append(
                _make_issue(
                    "date_ambiguity_check",
                    8,
                    "warning",
                    v_label,
                    f"Vaccine date '{v_date_raw}' for '{v_name}' is ambiguous between DD/MM and MM/DD.",
                    card_value=v_date_raw,
                    expected="Unambiguous YYYY-MM-DD",
                )
            )

        dose_dt = parse_date_safe(str(v_date_raw) if v_date_raw else None)

        # Rule 3: dose date >= DOB
        if dose_dt and dob_dt and dose_dt < dob_dt:
            issues.append(
                _make_issue(
                    "dose_date_gte_dob",
                    3,
                    "error",
                    v_label,
                    f"Dose date ({dose_dt.isoformat()}) for '{v_name}' is before child's DOB ({dob_dt.isoformat()}).",
                    card_value=str(v_date_raw),
                    expected=f">= {dob_dt.isoformat()}",
                )
            )

        # Rule 4: dose date <= visit_date
        if dose_dt and visit_dt and dose_dt > visit_dt:
            issues.append(
                _make_issue(
                    "dose_date_lte_visit_date",
                    4,
                    "error",
                    v_label,
                    f"Dose date ({dose_dt.isoformat()}) for '{v_name}' is after visit date ({visit_dt.isoformat()}).",
                    card_value=str(v_date_raw),
                    expected=f"<= {visit_dt.isoformat()}",
                )
            )

        # Collect for Rule 5 (dose order) and Rule 12 (duplicate dose)
        if v_name and v_dose_raw is not None:
            try:
                dose_num = int(re.sub(r"\D", "", str(v_dose_raw)) or "0")
            except ValueError:
                dose_num = 0
            if dose_num > 0:
                canon_name = allowed_lower.get(str(v_name).strip().lower(), str(v_name).strip())
                doses_by_vaccine.setdefault(canon_name, []).append((dose_num, dose_dt, v_date_raw, idx))

    # Rule 5: Dose order (dose 1 <= dose 2 <= dose 3) & Rule 12 duplicate doses
    for v_name, dose_entries in doses_by_vaccine.items():
        seen_doses: dict[int, int] = {}
        for dose_num, _, _, idx in dose_entries:
            if dose_num in seen_doses:
                issues.append(
                    _make_issue(
                        "unreadable_or_duplicate_vaccine",
                        12,
                        "error",
                        f"vaccines[{idx}] ({v_name})",
                        f"Duplicate dose {dose_num} recorded for '{v_name}'.",
                    )
                )
            seen_doses[dose_num] = idx

        sorted_by_dose = sorted(dose_entries, key=lambda x: x[0])
        for i in range(len(sorted_by_dose) - 1):
            d1_num, d1_dt, d1_raw, _ = sorted_by_dose[i]
            d2_num, d2_dt, d2_raw, idx2 = sorted_by_dose[i + 1]
            if d1_dt and d2_dt and d1_dt > d2_dt:
                issues.append(
                    _make_issue(
                        "dose_order",
                        5,
                        "error",
                        f"vaccines[{idx2}] ({v_name})",
                        f"Dose {d1_num} ({d1_raw}) for '{v_name}' is dated after Dose {d2_num} ({d2_raw}).",
                        card_value=f"Dose {d1_num}: {d1_raw}, Dose {d2_num}: {d2_raw}",
                        expected=f"Dose {d1_num} <= Dose {d2_num}",
                    )
                )

    # Rule 6: Spoken DOB == Card DOB conflict check (normalized to YYYY-MM-DD)
    card_dob_val = _extract_field_value(card_fields.get("dob"))[0]
    spoken_dob_val = _extract_field_value(speech_fields.get("dob"))[0]
    if card_dob_val and spoken_dob_val:
        card_dob_norm = normalize_date_iso(str(card_dob_val))
        spoken_dob_norm = normalize_date_iso(str(spoken_dob_val))
        mismatch = (card_dob_norm or "").lower() != (spoken_dob_norm or "").lower()
        if mismatch:
            conflict = _make_issue(
                "spoken_vs_card_dob_conflict",
                6,
                "error",
                "dob",
                f"Spoken DOB ('{spoken_dob_norm}') conflicts with Card DOB ('{card_dob_norm}').",
                card_value=str(card_dob_norm),
                spoken_value=str(spoken_dob_norm),
                expected="Matching DOB between card and spoken statement",
            )
            issues.append(conflict)
            conflicts.append(conflict)

    # Rule 7: Fuzzy name match via rapidfuzz (normalized, >= 85)
    for name_key in ["child_name", "mother_name"]:
        card_name = _extract_field_value(card_fields.get(name_key))[0]
        spoken_name = _extract_field_value(speech_fields.get(name_key))[0]
        if card_name and spoken_name:
            score = compute_name_similarity(str(card_name), str(spoken_name))
            if score < fuzzy_threshold:
                conflict = _make_issue(
                    "fuzzy_name_match",
                    7,
                    "warning",
                    name_key,
                    f"Spoken {name_key} ('{spoken_name}') differs from Card {name_key} ('{card_name}') (similarity {score:.0f}% < {fuzzy_threshold:.0f}%).",
                    card_value=str(card_name),
                    spoken_value=str(spoken_name),
                    expected=f"Similarity >= {fuzzy_threshold:.0f}%",
                )
                issues.append(conflict)
                conflicts.append(conflict)

    # Rule 10 & 11 on top-level fields
    for f_key, (f_val, f_conf, f_status) in resolved.items():
        if f_val is not None and f_conf < conf_threshold and f_status != "confirmed":
            issues.append(
                _make_issue(
                    "confidence_gate",
                    10,
                    "warning",
                    f_key,
                    f"Field '{f_key}' has low confidence ({f_conf:.2f} < {conf_threshold}) and requires confirmation.",
                    card_value=f_val,
                )
            )
        if f_status == "extracted_unconfirmed":
            issues.append(
                _make_issue(
                    "status_tracking",
                    11,
                    "warning",
                    f_key,
                    f"Field '{f_key}' is extracted_unconfirmed and requires ASHA confirmation.",
                    card_value=f_val,
                )
            )

    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]

    rule_catalog = [
        (1, "Mandatory fields"),
        (2, "DOB <= visit date"),
        (3, "Dose date >= DOB"),
        (4, "Dose date <= visit date"),
        (5, "Dose order"),
        (6, "DOB match (card vs speech)"),
        (7, "Name match (fuzzy)"),
        (8, "Date ambiguity"),
        (9, "Allowed vaccine name"),
        (10, "Confidence gate"),
        (11, "Confirmation status"),
        (12, "Unreadable / duplicate dose"),
    ]
    failed_rule_nums = {i.get("rule_number") for i in issues if i.get("rule_number") is not None}
    rule_results = [
        {
            "rule_number": num,
            "name": name,
            "passed": num not in failed_rule_nums,
            "issue_count": sum(1 for i in issues if i.get("rule_number") == num),
        }
        for num, name in rule_catalog
    ]

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issues": issues,
        "conflicts": conflicts,
        "status_summary": status_summary,
        "rules_evaluated": 12,
        "rule_results": rule_results,
        "rules_passed": [r for r in rule_results if r["passed"]],
        "rules_failed": [r for r in rule_results if not r["passed"]],
    }


DATE_FIELDS = {"dob", "visit_date"}


def cross_check_card_vs_speech(
    visit_data: dict[str, Any], task_pack: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Compare card extraction vs. speech extraction.

    Marks exact high-confidence non-date matches as 'matched_ready' ('Matched — Ready to Confirm')
    eligible for bulk confirmation. NEVER marks dates, conflicts, missing/unreadable fields, or
    low-confidence values (< threshold) for bulk confirmation.
    """
    pack = task_pack or load_task_pack()
    conf_threshold = float(pack.get("confidence_threshold", 0.8))
    fuzzy_threshold = float(pack.get("fuzzy_name_threshold", 85))

    fields = visit_data.get("fields", {})
    card_fields = visit_data.get("card_extraction", {})
    speech_fields = visit_data.get("speech_extraction", {})
    vaccines = visit_data.get("vaccines", [])

    items: list[dict[str, Any]] = []
    all_keys = list(dict.fromkeys(list(fields.keys()) + ["child_name", "dob", "mother_name", "visit_date"]))

    for key in all_keys:
        f_val, f_conf, f_status = _extract_field_value(fields.get(key))
        c_val, c_conf, c_status = _extract_field_value(card_fields.get(key))
        s_val, s_conf, s_status = _extract_field_value(speech_fields.get(key))

        is_date = key in DATE_FIELDS
        has_card = c_val is not None and str(c_val).strip() != "" and c_status != "unreadable"
        has_speech = s_val is not None and str(s_val).strip() != "" and s_status != "unreadable"

        # Determine conflict using normalized ISO dates & normalized rapidfuzz names
        is_conflict = False
        if has_card and has_speech:
            if is_date:
                c_norm = normalize_date_iso(str(c_val))
                s_norm = normalize_date_iso(str(s_val))
                is_conflict = (c_norm or "").lower() != (s_norm or "").lower()
            else:
                score = compute_name_similarity(str(c_val), str(s_val))
                is_conflict = score < fuzzy_threshold

        effective_conf = min(c_conf, s_conf) if (has_card and has_speech) else f_conf

        if f_status == "confirmed":
            if is_conflict:
                cc_status = "conflict_resolved"
                label = "Conflict Resolved"
            else:
                cc_status = "confirmed"
                label = "Confirmed"
            can_bulk_confirm = False
            requires_manual = False
        elif is_conflict:
            cc_status = "conflict"
            label = "Conflict — Manual Confirmation Required"
            can_bulk_confirm = False
            requires_manual = True
        elif f_status in {"missing", "unreadable"} or f_val is None or str(f_val).strip() == "":
            cc_status = "missing_or_unreadable"
            label = "Missing / Unreadable — Manual Entry Required"
            can_bulk_confirm = False
            requires_manual = True
        elif is_date:
            # Never silently auto-confirm dates
            cc_status = "manual_date_required"
            label = "Date — Manual Confirmation Required"
            can_bulk_confirm = False
            requires_manual = True
        elif effective_conf < conf_threshold:
            cc_status = "low_confidence"
            label = f"Low Confidence ({effective_conf:.0%}) — Manual Review Required"
            can_bulk_confirm = False
            requires_manual = True
        elif has_card and has_speech and not is_conflict and effective_conf >= conf_threshold:
            cc_status = "matched_ready"
            label = "Matched — Ready to Confirm"
            can_bulk_confirm = True
            requires_manual = False
        else:
            cc_status = "single_source_manual"
            label = "Single Source — Manual Confirmation Required"
            can_bulk_confirm = False
            requires_manual = True

        items.append(
            {
                "field": key,
                "value": f_val,
                "card_value": c_val if has_card else None,
                "spoken_value": s_val if has_speech else None,
                "confidence": effective_conf,
                "status": f_status,
                "cross_check_status": cc_status,
                "label": label,
                "can_bulk_confirm": can_bulk_confirm,
                "requires_manual_confirmation": requires_manual,
                "is_date": is_date,
            }
        )

    # Vaccines always have dates -> always require manual confirmation if not yet confirmed
    vaccine_items: list[dict[str, Any]] = []
    for idx, v in enumerate(vaccines):
        if not isinstance(v, dict):
            continue
        v_status = v.get("status") or "extracted_unconfirmed"
        v_conf = float(v.get("confidence") or 0.0)
        vaccine_items.append(
            {
                "index": idx,
                "name": v.get("name"),
                "dose": v.get("dose"),
                "date": v.get("date"),
                "confidence": v_conf,
                "status": v_status,
                "can_bulk_confirm": False,  # Never auto-confirm vaccine dates
                "requires_manual_confirmation": v_status != "confirmed",
                "label": "Confirmed" if v_status == "confirmed" else "Vaccine Date — Manual Confirmation Required",
            }
        )

    bulk_confirmable_fields = [it["field"] for it in items if it["can_bulk_confirm"]]
    return {
        "items": items,
        "vaccines": vaccine_items,
        "bulk_confirmable_fields": bulk_confirmable_fields,
        "matched_ready_count": len(bulk_confirmable_fields),
        "manual_required_count": sum(1 for it in items if it["requires_manual_confirmation"])
        + sum(1 for vit in vaccine_items if vit["requires_manual_confirmation"]),
    }
