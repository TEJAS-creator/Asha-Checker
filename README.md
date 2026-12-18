# AshChecker

**A voice-and-vision documentation copilot for ASHA immunization home visits.**  
AshChecker guides an ASHA worker through a structured home visit, extracts fields from the MCP immunization card photo and spoken notes, cross-checks and flags missing or conflicting evidence with proof attached, enforces a hard non-clinical authority boundary, and generates a review-ready JSON + PDF dossier for the ANM.

**Live App:** https://asha-checker.vercel.app/

![AshChecker Preview](docs/preview.png)

---

## Guided Workflow

1. **Visit Start** — Record Worker ID, Household ID, Visit Date, language, and explicit caregiver consent.
2. **Card Capture** — Capture or upload the immunization card photo with client-side Laplacian blur detection before Vision extraction.
3. **Speech Capture** — Record or enter code-mixed conversation (Whisper STT + LLM structured field extraction for beneficiary, household notes, symptoms, and referrals).
4. **Cross-Check & Confirm** — Compare card vs. speech values side by side; bulk-confirm exact high-confidence non-date matches while requiring manual confirmation for dates, conflicts, and low-confidence fields.
5. **Validation & Resolution Loop** — Run the 12-rule deterministic validation engine (mandatory fields, date bounds, dose order, DOB match, fuzzy name match, date ambiguity, allowed vaccines, confidence gate, and duplicate/unreadable checks) and resolve conflicts inline or mark items unresolved.
6. **Escalation Check** — Screen recorded transcripts, symptoms, and worker queries against the Clinical Authority Guard. Any medical, dosage, diagnosis, or schedule-eligibility question is refused (`"I can't advise on this. I've flagged it for your ANM or doctor."`) and attached to the escalation log.
7. **Dossier Sign-Off** — Review the complete evidence summary, add an optional ASHA note, sign off, and download the **JSON** and **PDF** AshChecker Review Dossier with workflow timeline, audit trail, and non-clinical disclaimer.

---

## Tech Stack

- **Frontend:** React 18, Vite, Tailwind CSS v4, `vite-plugin-pwa`, Lucide Icons (with persistent Light / Dark mode)
- **Backend:** FastAPI, Pydantic, RapidFuzz, ReportLab (PDF generation), `psycopg`
- **AI / Speech / Vision:** Groq Cloud API (Whisper STT, Vision extraction, LLM extraction & authority intent classifier)
- **Database:** Neon Postgres (`DATABASE_URL`) with automatic local SQLite + JSON fallback for offline development and tests
- **Hosting:** Vercel (static frontend + Python serverless `/api/index.py` colocated in `sin1`)

---

## Local Development

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Add GROQ_API_KEY (and optional DATABASE_URL)
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Run backend tests:
```bash
pytest -v
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173/ (Vite proxies `/api` requests to `http://127.0.0.1:8000`).

---

## Vercel Deployment

1. Import this repository in **Vercel** (Root Directory: `.`, Application Preset: **Other**).
2. Add Environment Variables in **Project Settings → Environment Variables** (without quotes):
   - `GROQ_API_KEY`
   - `DATABASE_URL` (Neon Postgres connection string)
3. Deploy — [vercel.json](vercel.json) builds `frontend/dist` and routes `/api/*` to [api/index.py](api/index.py).

---

## Non-Clinical Disclaimer

AshChecker is a documentation and verification assistant only. It does not provide medical advice, clinical diagnosis, treatment recommendations, or immunization scheduling decisions. All clinical questions and flagged escalations must be reviewed by a qualified ANM or Medical Officer.
