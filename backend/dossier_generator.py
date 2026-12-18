"""Dossier generator producing both structured JSON and ReportLab PDF ('AshChecker Review Dossier')."""

from __future__ import annotations

import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NON_CLINICAL_DISCLAIMER = (
    "NON-CLINICAL DISCLAIMER: AshChecker is a documentation and verification assistant only. "
    "It does not provide medical advice, clinical diagnosis, treatment recommendations, or "
    "immunization eligibility decisions. All clinical questions and flagged escalations must "
    "be reviewed by a qualified ANM or Medical Officer."
)

# Minimal Devanagari -> Latin transliteration map so Hindi/code-mixed spans render cleanly in PDF
_DEVANAGARI_MAP: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "अं": "am", "अः": "ah",
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ं": "n", "ः": "h", "ँ": "n",
    "्": "", "।": ".", "॥": ".",
    "०": "0", "१": "1", "२": "2", "३": "3", "४": "4",
    "५": "5", "६": "6", "७": "7", "८": "8", "९": "9",
}


def _transliterate_indic(text: str) -> str:
    """Convert Devanagari and other non-Latin-1 characters so ReportLab Helvetica never draws black boxes."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        # Check 2-char nukta combinations first
        if i + 1 < n and text[i : i + 2] in _DEVANAGARI_MAP:
            out.append(_DEVANAGARI_MAP[text[i : i + 2]])
            i += 2
            continue
        if ch in _DEVANAGARI_MAP:
            mapped = _DEVANAGARI_MAP[ch]
            # Add inherent 'a' after Devanagari consonant if next char is not a matra/virama
            if "\u0915" <= ch <= "\u0939":
                nxt = text[i + 1] if i + 1 < n else ""
                if nxt and ("\u093e" <= nxt <= "\u094d" or nxt in {"\u0902", "\u0903", "\u0901"}):
                    out.append(mapped)
                elif nxt and "\u0915" <= nxt <= "\u0939":
                    out.append(mapped + "a")
                else:
                    out.append(mapped)
            else:
                out.append(mapped)
            i += 1
            continue
        # Normalize accented Latin or fallback to ASCII if outside Latin-1
        try:
            ch.encode("latin-1")
            out.append(ch)
        except UnicodeEncodeError:
            norm = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode("ascii")
            if norm:
                out.append(norm)
        i += 1
    return "".join(out)


def _pdf_text(val: Any) -> str:
    """Return XML-escaped, Latin-1-safe string for ReportLab Paragraph."""
    if val is None:
        return "—"
    s = str(val)
    # Preserve em-dash by converting to ASCII hyphen if needed, or keep Latin-1
    s = s.replace("—", "-").replace("•", "-")
    s = _transliterate_indic(s)
    return xml_escape(s)


def _build_extracted_rows(visit: dict[str, Any]) -> list[dict[str, Any]]:
    """Build normalized extracted field rows for JSON and PDF tables."""
    rows: list[dict[str, Any]] = []
    fields = visit.get("fields", {})
    for key, obj in fields.items():
        if isinstance(obj, dict):
            rows.append(
                {
                    "field": key,
                    "value": obj.get("value") if obj.get("value") is not None else "—",
                    "source": obj.get("source") or "manual/merged",
                    "evidence_link": obj.get("evidence_link") or obj.get("span") or (
                        f"bbox:{obj.get('bbox')}" if obj.get("bbox") else "—"
                    ),
                    "confidence": f"{float(obj.get('confidence', 1.0)):.2f}" if obj.get("confidence") is not None else "—",
                    "status": obj.get("status") or "extracted_unconfirmed",
                }
            )
        else:
            rows.append(
                {
                    "field": key,
                    "value": str(obj) if obj is not None else "—",
                    "source": "visit",
                    "evidence_link": "—",
                    "confidence": "1.00",
                    "status": "confirmed" if obj else "missing",
                }
            )

    for idx, v in enumerate(visit.get("vaccines", [])):
        if not isinstance(v, dict):
            continue
        rows.append(
            {
                "field": f"vaccine[{idx}]: {v.get('name') or 'unknown'} (Dose {v.get('dose') or '?'})",
                "value": v.get("date") or "—",
                "source": v.get("source") or "card_vision",
                "evidence_link": f"bbox:{v.get('bbox')}" if v.get("bbox") else "—",
                "confidence": f"{float(v.get('confidence', 0.0)):.2f}",
                "status": v.get("status") or "extracted_unconfirmed",
            }
        )
    return rows


def build_dossier_payload(visit: dict[str, Any]) -> dict[str, Any]:
    """Build the structured JSON dossier payload."""
    validation = visit.get("validation_report") or {}
    issues = validation.get("issues") or []
    conflicts = validation.get("conflicts") or []
    unresolved = [i for i in issues if i.get("severity") in {"error", "warning"}]

    # Also surface any fields/vaccines whose status is missing, unreadable, or extracted_unconfirmed
    seen_fields = {str(u.get("field")) for u in unresolved}
    for f_key, f_obj in (visit.get("fields") or {}).items():
        if isinstance(f_obj, dict):
            st = f_obj.get("status")
            if st in {"missing", "unreadable", "extracted_unconfirmed"} and f_key not in seen_fields:
                unresolved.append(
                    {
                        "rule_id": "unresolved_field_status",
                        "rule_number": 11,
                        "severity": "warning",
                        "field": f_key,
                        "message": f"Field '{f_key}' has status '{st}' and remains unresolved.",
                    }
                )
    for idx, v in enumerate(visit.get("vaccines") or []):
        if isinstance(v, dict):
            st = v.get("status")
            v_label = f"vaccines[{idx}] ({v.get('name') or 'unknown'})"
            if st in {"missing", "unreadable", "extracted_unconfirmed"} and v_label not in seen_fields:
                unresolved.append(
                    {
                        "rule_id": "unresolved_vaccine_status",
                        "rule_number": 11,
                        "severity": "warning",
                        "field": v_label,
                        "message": f"Vaccine '{v.get('name') or 'unknown'}' Dose {v.get('dose') or '?'} has status '{st}'.",
                    }
                )

    return {
        "title": "AshChecker Review Dossier",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "visit_id": visit.get("visit_id"),
        "asha_id": visit.get("asha_id") or "ASHA-LOCAL",
        "household_id": visit.get("household_id") or "—",
        "language": visit.get("language") or "—",
        "current_state": visit.get("current_state"),
        "header": {
            "visit_id": visit.get("visit_id"),
            "asha_id": visit.get("asha_id") or "ASHA-LOCAL",
            "household_id": visit.get("household_id") or "—",
            "language": visit.get("language") or "—",
            "visit_date": (visit.get("fields", {}).get("visit_date") or {}).get("value")
            if isinstance(visit.get("fields", {}).get("visit_date"), dict)
            else visit.get("fields", {}).get("visit_date"),
            "child_name": (visit.get("fields", {}).get("child_name") or {}).get("value")
            if isinstance(visit.get("fields", {}).get("child_name"), dict)
            else visit.get("fields", {}).get("child_name"),
            "dob": (visit.get("fields", {}).get("dob") or {}).get("value")
            if isinstance(visit.get("fields", {}).get("dob"), dict)
            else visit.get("fields", {}).get("dob"),
            "signed_off": bool(visit.get("signed_off", False)),
            "signed_off_at": visit.get("signed_off_at"),
            "asha_note": visit.get("asha_note"),
        },
        "extracted_fields": _build_extracted_rows(visit),
        "validation_report": {
            "passed": validation.get("passed", False),
            "error_count": validation.get("error_count", 0),
            "warning_count": validation.get("warning_count", 0),
            "rules_evaluated": validation.get("rules_evaluated", 12),
            "rules_passed": validation.get("rules_passed", []),
            "rules_failed": validation.get("rules_failed", []),
            "conflicts": conflicts,
        },
        "unresolved_issues": unresolved,
        "escalations": visit.get("escalations", []),
        "workflow_timeline": visit.get("timeline", []),
        "audit_trail": visit.get("audit_trail", []),
        "non_clinical_disclaimer": NON_CLINICAL_DISCLAIMER,
    }


def generate_dossier(visit: dict[str, Any], output_dir: str | Path) -> dict[str, str]:
    """Generate both structured JSON and ReportLab PDF files in output_dir."""
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    visit_id = visit.get("visit_id") or "visit"

    payload = build_dossier_payload(visit)
    json_path = out_path / f"{visit_id}_dossier.json"
    pdf_path = out_path / f"{visit_id}_dossier.pdf"

    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Build PDF with ReportLab
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DossierTitle",
        parent=styles["Heading1"],
        fontSize=18,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "DossierH2",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#0F766E"),
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "DossierBody",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#1E293B"),
    )
    disclaimer_style = ParagraphStyle(
        "Disclaimer",
        parent=styles["Normal"],
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#7F1D1D"),
        backColor=colors.HexColor("#FEF2F2"),
        borderPadding=6,
    )

    story: list[Any] = []

    # 1. Header
    story.append(Paragraph("AshChecker Review Dossier", title_style))
    hdr = payload["header"]
    header_text = (
        f"<b>Visit ID:</b> {_pdf_text(hdr.get('visit_id'))} &nbsp;|&nbsp; "
        f"<b>Visit Date:</b> {_pdf_text(hdr.get('visit_date') or '-')} &nbsp;|&nbsp; "
        f"<b>Child:</b> {_pdf_text(hdr.get('child_name') or '-')} &nbsp;|&nbsp; "
        f"<b>DOB:</b> {_pdf_text(hdr.get('dob') or '-')}<br/>"
        f"<b>ASHA ID:</b> {_pdf_text(payload.get('asha_id'))} &nbsp;|&nbsp; "
        f"<b>Household:</b> {_pdf_text(hdr.get('household_id') or '-')} &nbsp;|&nbsp; "
        f"<b>Language:</b> {_pdf_text(hdr.get('language') or '-')}<br/>"
        f"<b>Generated:</b> {_pdf_text(payload.get('generated_at'))} &nbsp;|&nbsp; "
        f"<b>Signed Off:</b> {'Yes' if hdr.get('signed_off') else 'No'}"
    )
    story.append(Paragraph(header_text, body_style))
    story.append(Spacer(1, 8))

    # 2. Extracted Fields Table
    story.append(Paragraph("Extracted Fields", h2_style))
    ef_data = [["Field", "Value", "Source", "Evidence Link", "Conf.", "Status"]]
    for row in payload["extracted_fields"]:
        ef_data.append(
            [
                Paragraph(_pdf_text(row["field"]), body_style),
                Paragraph(_pdf_text(row["value"]), body_style),
                Paragraph(_pdf_text(row["source"]), body_style),
                Paragraph(_pdf_text(row["evidence_link"]), body_style),
                _pdf_text(row["confidence"]),
                _pdf_text(row["status"]),
            ]
        )
    ef_table = Table(ef_data, colWidths=[34 * mm, 32 * mm, 24 * mm, 38 * mm, 14 * mm, 34 * mm])
    ef_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F766E")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    story.append(ef_table)

    # 3. Validation Report (Side-by-Side Conflicts)
    story.append(Paragraph("Validation Report (Side-by-Side Conflicts)", h2_style))
    vr = payload["validation_report"]
    story.append(
        Paragraph(
            f"Passed: <b>{vr['passed']}</b> | Errors: <b>{vr['error_count']}</b> | Warnings: <b>{vr['warning_count']}</b>",
            body_style,
        )
    )
    if vr["conflicts"]:
        c_data = [["Field", "Card Value", "Spoken Value", "Message"]]
        for c in vr["conflicts"]:
            c_data.append(
                [
                    Paragraph(_pdf_text(c.get("field")), body_style),
                    Paragraph(_pdf_text(c.get("card_value") or "-"), body_style),
                    Paragraph(_pdf_text(c.get("spoken_value") or "-"), body_style),
                    Paragraph(_pdf_text(c.get("message")), body_style),
                ]
            )
        c_table = Table(c_data, colWidths=[28 * mm, 38 * mm, 38 * mm, 72 * mm])
        c_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#B45309")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(Spacer(1, 4))
        story.append(c_table)
    else:
        story.append(Paragraph("No side-by-side conflicts detected.", body_style))

    # 4. Unresolved Issues
    story.append(Paragraph("Unresolved Issues", h2_style))
    if payload["unresolved_issues"]:
        for iss in payload["unresolved_issues"]:
            story.append(
                Paragraph(
                    f"- [{_pdf_text(str(iss.get('severity', '')).upper())}] (Rule {_pdf_text(iss.get('rule_number'))}) {_pdf_text(iss.get('message'))}",
                    body_style,
                )
            )
    else:
        story.append(Paragraph("None.", body_style))

    # 5. Escalations
    story.append(Paragraph("Escalations", h2_style))
    if payload["escalations"]:
        for esc in payload["escalations"]:
            story.append(
                Paragraph(
                    f"- <b>{_pdf_text(esc.get('reason') or 'Flagged')}</b> - Query: \"{_pdf_text(esc.get('text', ''))}\" | Reply: \"{_pdf_text(esc.get('reply', ''))}\"",
                    body_style,
                )
            )
    else:
        story.append(Paragraph("No clinical authority escalations triggered.", body_style))

    # 6. Workflow Timeline
    story.append(Paragraph("Workflow Timeline", h2_style))
    if payload["workflow_timeline"]:
        for ev in payload["workflow_timeline"]:
            story.append(
                Paragraph(
                    f"- {_pdf_text(ev.get('timestamp', ''))} - <b>{_pdf_text(ev.get('state', ''))}</b>: {_pdf_text(ev.get('note', ''))}",
                    body_style,
                )
            )
    else:
        story.append(Paragraph("No workflow transitions recorded.", body_style))

    # 7. Append-Only Audit Trail
    story.append(Paragraph("Append-Only Audit Trail", h2_style))
    if payload["audit_trail"]:
        for entry in payload["audit_trail"]:
            story.append(
                Paragraph(
                    f"- #{_pdf_text(entry.get('seq', '?'))} [{_pdf_text(entry.get('timestamp', ''))}] <b>{_pdf_text(entry.get('action', ''))}</b>: {_pdf_text(entry.get('detail', ''))}",
                    body_style,
                )
            )
    else:
        story.append(Paragraph("No audit entries recorded.", body_style))

    # 8. Non-Clinical Disclaimer
    story.append(Spacer(1, 10))
    story.append(Paragraph(NON_CLINICAL_DISCLAIMER, disclaimer_style))

    doc.build(story)

    return {
        "json_path": str(json_path),
        "pdf_path": str(pdf_path),
    }
