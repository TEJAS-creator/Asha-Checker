const API_BASE = import.meta.env.VITE_API_BASE || "";

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, options);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  health: () => request("/api/health"),
  getTaskPack: () => request("/api/task-pack"),
  listVisits: () => request("/api/visits"),
  createVisit: (payload) =>
    request("/api/visits", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getVisit: (visitId) => request(`/api/visits/${visitId}`),
  updateState: (visitId, state, note = "") =>
    request(`/api/visits/${visitId}/state`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ state, note }),
    }),
  updateFields: (visitId, payload) =>
    request(`/api/visits/${visitId}/fields`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  transcribeAudio: (visitId, blob, sourceStep = "beneficiary_id") => {
    const fd = new FormData();
    fd.append("file", blob, "recording.webm");
    if (visitId) fd.append("visit_id", visitId);
    fd.append("source_step", sourceStep);
    return request("/api/transcribe", {
      method: "POST",
      body: fd,
    });
  },
  extractSpeech: (visitId, transcript, sourceStep = "beneficiary_id") =>
    request(`/api/visits/${visitId}/extract-speech`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ transcript, source_step: sourceStep }),
    }),
  extractCard: (visitId, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return request(`/api/visits/${visitId}/extract-card`, {
      method: "POST",
      body: fd,
    });
  },
  validateVisit: (visitId) =>
    request(`/api/visits/${visitId}/validate`, { method: "POST" }),
  crossCheckVisit: (visitId) =>
    request(`/api/visits/${visitId}/cross-check`, { method: "POST" }),
  confirmMatched: (visitId) =>
    request(`/api/visits/${visitId}/confirm-matched`, { method: "POST" }),
  authorityCheck: (visitId, text) =>
    request(visitId ? `/api/authority-check?visit_id=${encodeURIComponent(visitId)}` : "/api/authority-check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, use_llm: true }),
    }),
  escalationScan: (visitId) =>
    request(`/api/visits/${visitId}/escalation-scan`, { method: "POST" }),
  generateDossier: (visitId, signedOff = true, ashaNote = "") =>
    request(`/api/visits/${visitId}/dossier`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ signed_off: signedOff, asha_note: ashaNote }),
    }),
  cardImageUrl: (visitId) => `${API_BASE}/api/visits/${visitId}/card-image`,
  dossierJsonUrl: (visitId) => `${API_BASE}/api/visits/${visitId}/dossier/json`,
  dossierPdfUrl: (visitId) => `${API_BASE}/api/visits/${visitId}/dossier/pdf`,
};
