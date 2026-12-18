import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  Download,
  Edit3,
  FileText,
  Globe,
  History,
  Loader2,
  Mic,
  Moon,
  Plus,
  ShieldAlert,
  Sparkles,
  Sun,
} from "lucide-react";
import { api } from "./api";
import CardCapture from "./components/CardCapture";
import VoiceRecorderModal from "./components/VoiceRecorderModal";

const LANGUAGES = [
  "English/Code-mixed",
  "Hindi",
  "Tamil",
  "Kannada",
  "Telugu",
];

function StatusPill({ status }) {
  const label = status === "extracted_unconfirmed" ? "unconfirmed" : status || "missing";
  const styles =
    label === "confirmed"
      ? "bg-[#0A0A0A] text-white border-[#0A0A0A]"
      : label === "unconfirmed"
      ? "bg-white text-[#0A0A0A] border-black/30"
      : label === "unreadable"
      ? "bg-neutral-200 text-[#0A0A0A] border-black/20 line-through"
      : "bg-neutral-100 text-neutral-500 border-[#E5E5E5]";

  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium tracking-wide uppercase border ${styles}`}
    >
      {label}
    </span>
  );
}

function SourceTag({ source }) {
  const tag =
    source === "card_vision"
      ? "card"
      : source === "speech_extraction"
      ? "speech"
      : source === "both"
      ? "both"
      : source || "manual";
  return (
    <span className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono bg-neutral-100 text-neutral-600 border border-[#E5E5E5]">
      {tag}
    </span>
  );
}

export default function App() {
  const [taskPack, setTaskPack] = useState(null);
  const [visits, setVisits] = useState([]);
  const [visit, setVisit] = useState(null);
  const [showHistory, setShowHistory] = useState(false);
  const [showVoiceModal, setShowVoiceModal] = useState(false);
  const [darkMode, setDarkMode] = useState(() =>
    typeof document !== "undefined" && document.documentElement.classList.contains("dark")
  );

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    try {
      localStorage.setItem("ashchecker_theme", darkMode ? "dark" : "light");
    } catch {
      // ignore storage errors
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", darkMode ? "#0B0B0D" : "#0A0A0A");
  }, [darkMode]);

  // Visit Start & Consent state
  const [workerId, setWorkerId] = useState("ASHA-001");
  const [householdId, setHouseholdId] = useState("HH-104");
  const [visitDate, setVisitDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [language, setLanguage] = useState("English/Code-mixed");
  const [consentGiven, setConsentGiven] = useState(false);

  // Field & workflow state
  const [transcriptInput, setTranscriptInput] = useState("");
  const [guardQuery, setGuardQuery] = useState("");
  const [ashaNote, setAshaNote] = useState("");
  const [editingField, setEditingField] = useState(null);
  const [editValue, setEditValue] = useState("");
  const [selectedBbox, setSelectedBbox] = useState(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [escalationAlert, setEscalationAlert] = useState(null);
  const [resolvingKey, setResolvingKey] = useState(null);
  const [resolveValue, setResolveValue] = useState("");
  const [guardLastResult, setGuardLastResult] = useState(null);
  const [scanSummary, setScanSummary] = useState(null);
  const [signoffConfirmed, setSignoffConfirmed] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [tp, vList] = await Promise.all([api.getTaskPack(), api.listVisits()]);
        setTaskPack(tp);
        setVisits(vList.visits || []);
      } catch (e) {
        setError(e.message);
      }
    })();
  }, []);

  const refreshVisitList = async () => {
    const vList = await api.listVisits();
    setVisits(vList.visits || []);
  };

  const handleStartVisit = async () => {
    if (!consentGiven) return;
    setLoading(true);
    setError("");
    setEscalationAlert(null);
    try {
      const created = await api.createVisit({
        asha_id: workerId,
        household_id: householdId,
        language,
        consent_given: consentGiven,
        visit_date: visitDate,
      });
      const advanced = await api.updateState(created.visit_id, "card_capture", "Consent confirmed; starting Card Capture");
      setVisit(advanced);
      await refreshVisitList();
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleSelectVisit = async (id) => {
    setLoading(true);
    setError("");
    try {
      const loaded = await api.getVisit(id);
      setVisit(loaded);
      setShowHistory(false);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const states = taskPack?.workflow_states || [];
  const currentIdx = Math.max(
    0,
    states.findIndex((s) => s.id === visit?.current_state)
  );
  const progressPct = states.length > 0 ? Math.round(((currentIdx + 1) / states.length) * 100) : 0;

  const goToState = async (stateId, note = "") => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      let updated = await api.updateState(visit.visit_id, stateId, note);
      if (stateId === "cross_check_confirm") {
        const ccRes = await api.crossCheckVisit(visit.visit_id);
        if (ccRes.visit) updated = ccRes.visit;
      } else if (stateId === "validation_run") {
        const valRes = await api.validateVisit(visit.visit_id);
        if (valRes.visit) updated = valRes.visit;
      } else if (stateId === "escalation_check") {
        const scanRes = await api.escalationScan(visit.visit_id);
        if (scanRes.visit) updated = scanRes.visit;
        setScanSummary({
          scanned_count: scanRes.scanned_count || 0,
          newly_flagged: scanRes.newly_flagged?.length || 0,
        });
      } else if (stateId === "dossier_signoff" && !updated.validation_report) {
        const valRes = await api.validateVisit(visit.visit_id);
        if (valRes.visit) updated = valRes.visit;
      }
      setVisit(updated);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleConfirmMatched = async () => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.confirmMatched(visit.visit_id);
      if (res.visit) setVisit(res.visit);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleExtractSpeech = async () => {
    if (!visit || !transcriptInput.trim()) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.extractSpeech(visit.visit_id, transcriptInput, visit.current_state);
      setVisit(res.visit);
      if (res.authority_guard?.escalate) {
        setEscalationAlert(res.authority_guard);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleCardUploadFile = async (file) => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.extractCard(visit.visit_id, file);
      setVisit(res.visit);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleConfirmField = async (key, value, status = "confirmed") => {
    if (!visit) return;
    setLoading(true);
    try {
      const existing = visit.fields?.[key] || {};
      const updated = await api.updateFields(visit.visit_id, {
        fields: {
          [key]: {
            ...existing,
            value,
            status,
            confidence: status === "confirmed" ? 1.0 : existing.confidence ?? 1.0,
          },
        },
      });
      setVisit(updated);
      setEditingField(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleConfirmVaccine = async (idx, patch) => {
    if (!visit) return;
    const nextVaccines = (visit.vaccines || []).map((v, i) => (i === idx ? { ...v, ...patch } : v));
    setLoading(true);
    try {
      const updated = await api.updateFields(visit.visit_id, { vaccines: nextVaccines });
      setVisit(updated);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleValidate = async () => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.validateVisit(visit.visit_id);
      setVisit(res.visit);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleAuthorityCheck = async () => {
    if (!visit || !guardQuery.trim()) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.authorityCheck(visit.visit_id, guardQuery);
      if (res.visit) setVisit(res.visit);
      setGuardLastResult({ text: guardQuery.trim(), ...res.authority_guard });
      if (res.authority_guard?.escalate) {
        setEscalationAlert(res.authority_guard);
      } else {
        setEscalationAlert(null);
      }
      setGuardQuery("");
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleScanEscalations = async () => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.escalationScan(visit.visit_id);
      if (res.visit) setVisit(res.visit);
      setScanSummary({
        scanned_count: res.scanned_count || 0,
        newly_flagged: res.newly_flagged?.length || 0,
      });
      if (res.newly_flagged?.length > 0) {
        setEscalationAlert(res.newly_flagged[0]);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleResolveFieldAndRevalidate = async (key, value, status = "confirmed") => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const existing = visit.fields?.[key] || {};
      await api.updateFields(visit.visit_id, {
        fields: {
          [key]: {
            ...existing,
            value,
            status,
            confidence: status === "confirmed" ? 1.0 : existing.confidence ?? 0.0,
          },
        },
      });
      const valRes = await api.validateVisit(visit.visit_id);
      if (valRes.visit) setVisit(valRes.visit);
      setResolvingKey(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleResolveVaccineAndRevalidate = async (idx, patch) => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const nextVaccines = (visit.vaccines || []).map((v, i) => (i === idx ? { ...v, ...patch } : v));
      await api.updateFields(visit.visit_id, { vaccines: nextVaccines });
      const valRes = await api.validateVisit(visit.visit_id);
      if (valRes.visit) setVisit(valRes.visit);
      setResolvingKey(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleGenerateDossier = async () => {
    if (!visit) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.generateDossier(visit.visit_id, true, ashaNote);
      setVisit(res.visit);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadDossier = async (format) => {
    if (!visit) return;
    setError("");
    try {
      const url = format === "pdf" ? api.dossierPdfUrl(visit.visit_id) : api.dossierJsonUrl(visit.visit_id);
      const res = await fetch(url);
      if (!res.ok) {
        throw new Error(`Download failed (${res.status})`);
      }
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = `${visit.visit_id}_dossier.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(objUrl);
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <div className="min-h-screen bg-[#F7F7F7] text-[#0A0A0A] flex flex-col max-w-2xl mx-auto border-x border-[#E5E5E5]">
      {/* Sticky Glass Header & Visit Stepper */}
      <header className="sticky top-0 z-30 bg-white/70 backdrop-blur-xl border-b border-black/10 shadow-sm">
        <div className="px-4 py-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-[#0A0A0A] text-white flex items-center justify-center font-bold text-sm">
              A
            </div>
            <div>
              <h1 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
                AshChecker
              </h1>
              <p className="text-[11px] text-neutral-500">
                Documentation Assistant
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Compact Language Selector */}
            <div className="flex items-center gap-1 px-2 py-1 rounded-xl bg-white/80 border border-[#E5E5E5] text-[11px]">
              <Globe className="w-3.5 h-3.5 text-neutral-500" strokeWidth={1.5} />
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                aria-label="Language selector"
                className="bg-transparent text-[#0A0A0A] font-medium focus:outline-none cursor-pointer"
              >
                {LANGUAGES.map((lang) => (
                  <option key={lang} value={lang}>
                    {lang}
                  </option>
                ))}
              </select>
            </div>

            <button
              onClick={() => setDarkMode((d) => !d)}
              className="p-2 rounded-xl bg-white/80 border border-[#E5E5E5] hover:bg-neutral-100 text-[#0A0A0A] transition"
              title={darkMode ? "Switch to Light Mode" : "Switch to Dark Mode"}
              aria-label={darkMode ? "Switch to Light Mode" : "Switch to Dark Mode"}
            >
              {darkMode ? (
                <Sun className="w-4 h-4" strokeWidth={1.5} />
              ) : (
                <Moon className="w-4 h-4" strokeWidth={1.5} />
              )}
            </button>

            <button
              onClick={() => {
                setShowHistory((v) => {
                  const next = !v;
                  if (next) refreshVisitList().catch(() => {});
                  return next;
                });
              }}
              className="p-2 rounded-xl bg-white/80 border border-[#E5E5E5] hover:bg-neutral-100 text-[#0A0A0A] transition"
              title="Visit History"
            >
              <History className="w-4 h-4" strokeWidth={1.5} />
            </button>

            {visit && (
              <button
                onClick={() => {
                  setVisit(null);
                  setConsentGiven(false);
                  setEscalationAlert(null);
                }}
                className="p-2 rounded-xl bg-[#0A0A0A] text-white hover:bg-neutral-800 transition"
                title="New Visit"
              >
                <Plus className="w-4 h-4" strokeWidth={1.5} />
              </button>
            )}
          </div>
        </div>

        {/* Horizontal Progress Bar & Stepper */}
        {visit && states.length > 0 && (
          <div className="px-4 pb-3 space-y-2">
            <div className="w-full h-1 bg-neutral-200 rounded-full overflow-hidden">
              <div
                className="h-full bg-[#0A0A0A] transition-all duration-300"
                style={{ width: `${progressPct}%` }}
              />
            </div>
            <div className="flex gap-1.5 overflow-x-auto no-scrollbar">
              {states.map((s, idx) => {
                const active = s.id === visit.current_state;
                const done = idx < currentIdx;
                return (
                  <button
                    key={s.id}
                    onClick={() => goToState(s.id)}
                    className={`shrink-0 px-2.5 py-1 rounded-full text-[11px] font-medium border transition ${
                      active
                        ? "bg-[#0A0A0A] text-white border-[#0A0A0A]"
                        : done
                        ? "bg-white text-[#0A0A0A] border-black/20"
                        : "bg-transparent text-neutral-400 border-[#E5E5E5]"
                    }`}
                  >
                    {idx + 1}. {s.label}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </header>

      {/* Critical Escalation Alert (minimal color tint reserved only for critical alerts) */}
      {escalationAlert?.escalate && (
        <div className="mx-4 mt-4 p-3.5 rounded-2xl border border-rose-300 bg-rose-50/90 text-rose-950 shadow-sm">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="w-4 h-4 text-rose-700 shrink-0 mt-0.5" strokeWidth={1.75} />
            <div className="space-y-0.5">
              <div className="text-xs font-semibold">Clinical Authority Guard</div>
              <p className="text-xs">{escalationAlert.reply}</p>
              {escalationAlert.reason && (
                <p className="text-[11px] text-rose-800">Reason: {escalationAlert.reason}</p>
              )}
            </div>
          </div>
        </div>
      )}

      {error && (
        <div className="mx-4 mt-4 p-3 rounded-2xl border border-black/20 bg-white text-xs text-[#0A0A0A] flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" strokeWidth={1.5} />
          <span>{error}</span>
        </div>
      )}

      {/* Visit History Drawer */}
      {showHistory && (
        <div className="mx-4 mt-4 p-4 bg-white/80 backdrop-blur-xl rounded-2xl border border-black/10 shadow-sm space-y-2.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-neutral-400">
            Recent Visits ({visits.length})
          </div>
          {visits.length === 0 ? (
            <p className="text-xs text-neutral-500">No visits recorded yet.</p>
          ) : (
            <div className="space-y-1.5 max-h-56 overflow-y-auto">
              {visits.map((v) => (
                <button
                  key={v.visit_id}
                  onClick={() => handleSelectVisit(v.visit_id)}
                  className="w-full text-left px-3 py-2.5 rounded-xl border border-[#E5E5E5] bg-white hover:bg-neutral-50 flex items-center justify-between text-xs"
                >
                  <div>
                    <div className="font-medium text-[#0A0A0A]">{v.visit_id}</div>
                    <div className="text-[11px] text-neutral-500">
                      {v.asha_id} • {v.current_state}
                    </div>
                  </div>
                  <StatusPill status={v.signed_off ? "confirmed" : "extracted_unconfirmed"} />
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1 p-4 space-y-4 pb-28">
        {(() => {
          const renderFieldCard = (key, obj) => {
            const val = obj?.value ?? "";
            const isEditing = editingField === key;
            return (
              <div
                key={key}
                onClick={() => obj?.bbox && setSelectedBbox(obj.bbox)}
                className="p-3 rounded-xl border border-[#E5E5E5] bg-white/90 space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-[#0A0A0A]">{key}</span>
                  <div className="flex items-center gap-1.5">
                    <SourceTag source={obj?.source} />
                    {obj?.confidence != null && (
                      <span className="text-[10px] font-mono text-neutral-500">
                        {(obj.confidence * 100).toFixed(0)}%
                      </span>
                    )}
                    <StatusPill status={obj?.status} />
                  </div>
                </div>

                {isEditing ? (
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={editValue}
                      onChange={(e) => setEditValue(e.target.value)}
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-[#0A0A0A] text-xs focus:outline-none"
                      autoFocus
                    />
                    <button
                      onClick={() => handleConfirmField(key, editValue, "confirmed")}
                      className="px-2.5 py-1.5 rounded-lg bg-[#0A0A0A] text-white text-[11px] font-medium"
                    >
                      Save
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-neutral-700 truncate">
                      {val || <span className="text-neutral-400 italic">empty / unreadable</span>}
                    </span>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          setEditingField(key);
                          setEditValue(val);
                        }}
                        className="px-2 py-1 rounded-lg border border-[#E5E5E5] hover:bg-neutral-100 text-[11px] text-[#0A0A0A] flex items-center gap-1"
                      >
                        <Edit3 className="w-3 h-3" strokeWidth={1.5} /> Edit
                      </button>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          handleConfirmField(key, val, "confirmed");
                        }}
                        className="px-2 py-1 rounded-lg bg-[#0A0A0A] text-white text-[11px] font-medium flex items-center gap-1"
                      >
                        <Check className="w-3 h-3" strokeWidth={1.5} /> Confirm
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          };

          // 1. Visit Start (visit_start): ONLY Visit Start & Consent card
          if (!visit || visit.current_state === "visit_start") {
            return (
              <div className="bg-white/80 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-5 space-y-5">
                <div>
                  <h2 className="text-lg font-semibold tracking-tight text-[#0A0A0A]">
                    Start Home Visit
                  </h2>
                  <p className="text-xs text-neutral-500 mt-1">
                    Non-clinical documentation & verification assistant. Confirm beneficiary consent to begin.
                  </p>
                </div>

                <div className="space-y-3.5">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[11px] font-medium text-neutral-600 mb-1">
                        Worker ID
                      </label>
                      <input
                        type="text"
                        value={visit ? visit.asha_id || workerId : workerId}
                        onChange={(e) => setWorkerId(e.target.value)}
                        disabled={Boolean(visit)}
                        className="w-full px-3 py-2.5 rounded-xl border border-[#E5E5E5] bg-white text-sm focus:outline-none focus:border-[#0A0A0A] disabled:bg-neutral-50"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-neutral-600 mb-1">
                        Household ID
                      </label>
                      <input
                        type="text"
                        value={visit ? visit.household_id || householdId : householdId}
                        onChange={(e) => setHouseholdId(e.target.value)}
                        disabled={Boolean(visit)}
                        className="w-full px-3 py-2.5 rounded-xl border border-[#E5E5E5] bg-white text-sm focus:outline-none focus:border-[#0A0A0A] disabled:bg-neutral-50"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-[11px] font-medium text-neutral-600 mb-1">
                      Visit Date
                    </label>
                    <input
                      type="date"
                      value={visit ? visit.fields?.visit_date?.value || visitDate : visitDate}
                      onChange={(e) => setVisitDate(e.target.value)}
                      disabled={Boolean(visit)}
                      className="w-full px-3 py-2.5 rounded-xl border border-[#E5E5E5] bg-white text-sm focus:outline-none focus:border-[#0A0A0A] disabled:bg-neutral-50"
                    />
                  </div>

                  {/* Explicit Consent Toggle */}
                  <label className="flex items-start gap-3 p-3.5 rounded-2xl border border-[#E5E5E5] bg-[#F7F7F7] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={visit ? Boolean(visit.consent_given ?? true) : consentGiven}
                      onChange={(e) => setConsentGiven(e.target.checked)}
                      disabled={Boolean(visit)}
                      className="mt-0.5 h-4 w-4 accent-[#0A0A0A] rounded"
                    />
                    <span className="text-xs text-neutral-700 leading-relaxed">
                      Beneficiary / caregiver has given verbal consent for voice recording and immunization card capture for documentation only.
                    </span>
                  </label>

                  {!visit ? (
                    <button
                      onClick={handleStartVisit}
                      disabled={loading || !consentGiven}
                      className="w-full py-3 rounded-2xl bg-[#0A0A0A] text-white text-sm font-medium flex items-center justify-center gap-2 hover:bg-neutral-800 transition disabled:opacity-35"
                    >
                      {loading ? <Loader2 className="w-4 h-4 animate-spin" strokeWidth={1.5} /> : <Plus className="w-4 h-4" strokeWidth={1.5} />}
                      Start Visit
                    </button>
                  ) : (
                    <button
                      onClick={() => goToState("card_capture", "Proceeding to Card Capture")}
                      disabled={loading}
                      className="w-full py-3 rounded-2xl bg-[#0A0A0A] text-white text-sm font-medium flex items-center justify-center gap-2 hover:bg-neutral-800 transition"
                    >
                      Continue to Card Capture <ChevronRight className="w-4 h-4" strokeWidth={1.5} />
                    </button>
                  )}
                </div>
              </div>
            );
          }

          return (
            <>
              {/* Optional floating Voice Recorder Modal */}
              {showVoiceModal && (
                <VoiceRecorderModal
                  visitId={visit.visit_id}
                  sourceStep={visit.current_state}
                  onClose={() => setShowVoiceModal(false)}
                  onResult={(res) => {
                    if (res.visit) setVisit(res.visit);
                    if (res.transcription?.transcript) {
                      setTranscriptInput(res.transcription.transcript);
                    }
                    if (res.authority_guard?.escalate) {
                      setEscalationAlert(res.authority_guard);
                    }
                  }}
                />
              )}

              {/* 2. Card Capture (Card-First) */}
              {visit.current_state === "card_capture" && (
                <div className="space-y-4">
                  <CardCapture onUploadFile={handleCardUploadFile} loading={loading} />
                  {visit.card_image_path && (
                    <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
                          Captured Card Preview
                        </span>
                        <span className="text-[11px] text-neutral-600 font-medium">
                          {visit.vaccines?.length || 0} vaccines extracted
                        </span>
                      </div>
                      <img
                        src={api.cardImageUrl(visit.visit_id)}
                        alt="Captured Immunization Card"
                        className="w-full h-auto rounded-xl border border-[#E5E5E5]"
                      />
                    </div>
                  )}
                </div>
              )}

              {/* 3. Speech Capture */}
              {visit.current_state === "speech_capture" && (
                <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
                        Speech Capture
                      </h3>
                      <p className="text-xs text-neutral-500">
                        Record conversation (Whisper STT) + LLM extraction for beneficiary, household notes & symptoms
                      </p>
                    </div>
                    <button
                      onClick={() => setShowVoiceModal(true)}
                      className="w-10 h-10 rounded-full bg-[#0A0A0A] text-white flex items-center justify-center shadow-sm hover:scale-105 transition"
                      title="Open Voice Recorder"
                    >
                      <Mic className="w-4 h-4" strokeWidth={1.5} />
                    </button>
                  </div>

                  <textarea
                    rows={4}
                    value={transcriptInput}
                    onChange={(e) => setTranscriptInput(e.target.value)}
                    placeholder="Record audio above or type/paste spoken conversation (e.g. 'Child Aarav Kumar, DOB 2025-02-01, mother Sita Devi, household notes...')..."
                    className="w-full p-3 rounded-xl border border-[#E5E5E5] bg-white text-xs focus:outline-none focus:border-[#0A0A0A]"
                  />

                  <button
                    onClick={handleExtractSpeech}
                    disabled={loading || !transcriptInput.trim()}
                    className="w-full py-2.5 rounded-xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-2 hover:bg-neutral-800 disabled:opacity-35"
                  >
                    {loading ? <Loader2 className="w-4 h-4 animate-spin" strokeWidth={1.5} /> : <Sparkles className="w-4 h-4" strokeWidth={1.5} />}
                    Extract Speech Fields (LLM)
                  </button>
                </div>
              )}

              {/* 4. Cross-Check & Confirm */}
              {visit.current_state === "cross_check_confirm" && (() => {
                const cc = visit.cross_check_report;
                const matchedCount = cc?.matched_ready_count || 0;
                const ccByField = Object.fromEntries((cc?.items || []).map((it) => [it.field, it]));
                return (
                  <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-4">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
                          Cross-Check & Confirm
                        </h3>
                        <p className="text-xs text-neutral-500">
                          Dates, conflicts, missing & low-confidence fields require manual confirmation.
                        </p>
                      </div>
                      <button
                        onClick={handleConfirmMatched}
                        disabled={loading || matchedCount === 0}
                        className="shrink-0 px-3 py-2 rounded-xl bg-[#0A0A0A] text-white text-xs font-medium disabled:opacity-35"
                      >
                        Confirm All Matched ({matchedCount})
                      </button>
                    </div>

                    <div className={`grid gap-4 ${visit.card_image_path ? "md:grid-cols-2" : "grid-cols-1"}`}>
                      {visit.card_image_path && (
                        <div className="space-y-2">
                          <div className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
                            Uploaded Card
                          </div>
                          <div className="relative rounded-xl overflow-hidden border border-[#E5E5E5] bg-white">
                            <img
                              src={api.cardImageUrl(visit.visit_id)}
                              alt="Immunization Card"
                              className="w-full h-auto block"
                            />
                            {selectedBbox && Array.isArray(selectedBbox) && selectedBbox.length === 4 && (
                              <div
                                className="absolute border-2 border-[#0A0A0A] bg-black/10 pointer-events-none"
                                style={{
                                  top: `${selectedBbox[0] / 10}%`,
                                  left: `${selectedBbox[1] / 10}%`,
                                  height: `${(selectedBbox[2] - selectedBbox[0]) / 10}%`,
                                  width: `${(selectedBbox[3] - selectedBbox[1]) / 10}%`,
                                }}
                              />
                            )}
                          </div>
                        </div>
                      )}

                      <div className="space-y-2.5">
                        {Object.entries(visit.fields || {}).map(([key, obj]) => {
                          const ccItem = ccByField[key];
                          return (
                            <div key={key} className="space-y-1">
                              {ccItem && ccItem.cross_check_status !== "confirmed" && (
                                <div className="flex items-center justify-between px-1 text-[10px]">
                                  <span
                                    className={`font-medium ${
                                      ccItem.cross_check_status === "conflict_resolved"
                                        ? "text-emerald-700"
                                        : ccItem.can_bulk_confirm
                                        ? "text-[#0A0A0A]"
                                        : ccItem.cross_check_status === "conflict"
                                        ? "text-rose-700"
                                        : "text-neutral-500"
                                    }`}
                                  >
                                    {ccItem.label}
                                  </span>
                                  {ccItem.card_value && ccItem.spoken_value && (
                                    <span className="text-neutral-400 font-mono truncate max-w-[160px]">
                                      card: {ccItem.card_value} | speech: {ccItem.spoken_value}
                                    </span>
                                  )}
                                </div>
                              )}
                              {renderFieldCard(key, obj)}
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    {(visit.vaccines || []).length > 0 && (
                      <div className="pt-2 border-t border-[#E5E5E5] space-y-2">
                        <div className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
                          Vaccine Dates — Manual Confirmation Required ({visit.vaccines.length})
                        </div>
                        <div className="space-y-2">
                          {visit.vaccines.map((v, idx) => (
                            <div
                              key={idx}
                              onClick={() => v.bbox && setSelectedBbox(v.bbox)}
                              className="p-2.5 rounded-xl border border-[#E5E5E5] bg-white flex items-center justify-between gap-2 text-xs cursor-pointer"
                            >
                              <div>
                                <div className="font-semibold text-[#0A0A0A]">
                                  {v.name || "Unknown"} • Dose {v.dose ?? "?"}
                                </div>
                                <div className="text-[11px] text-neutral-500 font-mono">
                                  {v.date || "unreadable"} • {((v.confidence || 0) * 100).toFixed(0)}%
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5">
                                <StatusPill status={v.status} />
                                {v.status !== "confirmed" && (
                                  <button
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleConfirmVaccine(idx, { status: "confirmed", confidence: 1.0 });
                                    }}
                                    className="px-2.5 py-1 rounded-lg bg-[#0A0A0A] text-white text-[11px] font-medium"
                                  >
                                    Confirm
                                  </button>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* 6. Validation & Resolution Loop */}
              {visit.current_state === "validation_run" && (() => {
                const vr = visit.validation_report;
                const ruleResults = vr?.rule_results || [];
                const issues = vr?.issues || [];
                return (
                  <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-4">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
                          12-Rule Deterministic Validation & Resolution
                        </h3>
                        <p className="text-xs text-neutral-500">
                          Fix conflicts or missing values below; anything remaining is marked unresolved for the ANM.
                        </p>
                      </div>
                      <button
                        onClick={handleValidate}
                        disabled={loading}
                        className="shrink-0 px-3.5 py-2 rounded-xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center gap-1.5"
                      >
                        {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" strokeWidth={1.5} />}
                        {vr ? "Re-run Rules" : "Run Rules"}
                      </button>
                    </div>

                    {vr ? (
                      <div className="space-y-3">
                        <div className="p-3 rounded-xl border border-[#E5E5E5] bg-white flex items-center justify-between text-xs">
                          <span className="font-semibold">
                            {vr.passed
                              ? "All critical rules passed"
                              : `${vr.error_count} error(s), ${vr.warning_count} warning(s) — resolve below or carry to dossier`}
                          </span>
                          <span className="font-mono text-[11px] text-neutral-500">
                            {vr.rules_passed?.length ?? 12 - (vr.rules_failed?.length ?? 0)}/{vr.rules_evaluated ?? 12} passed
                          </span>
                        </div>

                        {ruleResults.length > 0 && (
                          <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5">
                            {ruleResults.map((r) => (
                              <div
                                key={r.rule_number}
                                className={`px-2.5 py-1.5 rounded-lg border text-[11px] flex items-center justify-between gap-1 ${
                                  r.passed
                                    ? "bg-white border-[#E5E5E5] text-neutral-600"
                                    : "bg-neutral-100 border-[#0A0A0A] text-[#0A0A0A] font-medium"
                                }`}
                              >
                                <span className="truncate">
                                  {r.rule_number}. {r.name}
                                </span>
                                <span className="shrink-0 text-[10px] font-mono">
                                  {r.passed ? "PASS" : `${r.issue_count}`}
                                </span>
                              </div>
                            ))}
                          </div>
                        )}

                        {issues.length === 0 ? (
                          <div className="p-3 rounded-xl border border-[#E5E5E5] bg-white text-xs text-neutral-600 flex items-center gap-2">
                            <Check className="w-4 h-4 text-[#0A0A0A]" strokeWidth={1.75} />
                            No validation conflicts or missing mandatory fields detected.
                          </div>
                        ) : (
                          <div className="space-y-2.5">
                            <div className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
                              Resolution Loop ({issues.length} item{issues.length === 1 ? "" : "s"})
                            </div>
                            {issues.map((iss, idx) => {
                              const fieldKey = iss.field || "";
                              const isTopField = Boolean(visit.fields && Object.prototype.hasOwnProperty.call(visit.fields, fieldKey));
                              const vacMatch = fieldKey.match(/^vaccines\[(\d+)\]/);
                              const vacIdx = vacMatch ? Number(vacMatch[1]) : null;
                              const isEditingThis = resolvingKey === `issue-${idx}`;

                              return (
                                <div key={idx} className="p-3 rounded-xl border border-[#E5E5E5] bg-white space-y-2.5 text-xs">
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="font-semibold text-[#0A0A0A]">
                                      Rule {iss.rule_number}: {iss.rule_id}
                                    </span>
                                    <StatusPill status={iss.severity === "error" ? "unreadable" : "extracted_unconfirmed"} />
                                  </div>
                                  <p className="text-neutral-600">{iss.message}</p>

                                  {(iss.card_value || iss.spoken_value) && (
                                    <div className="grid grid-cols-2 gap-2 pt-0.5 text-[11px]">
                                      <div className="p-2 rounded-lg bg-[#F7F7F7] border border-[#E5E5E5] space-y-1">
                                        <span className="text-neutral-400 block">Card Value</span>
                                        <span className="font-medium text-[#0A0A0A] block">{iss.card_value || "—"}</span>
                                        {isTopField && iss.card_value && (
                                          <button
                                            onClick={() => handleResolveFieldAndRevalidate(fieldKey, iss.card_value, "confirmed")}
                                            disabled={loading}
                                            className="mt-1 px-2 py-1 rounded-md bg-[#0A0A0A] text-white text-[10px] font-medium"
                                          >
                                            Use Card
                                          </button>
                                        )}
                                      </div>
                                      <div className="p-2 rounded-lg bg-[#F7F7F7] border border-[#E5E5E5] space-y-1">
                                        <span className="text-neutral-400 block">Spoken Value</span>
                                        <span className="font-medium text-[#0A0A0A] block">{iss.spoken_value || "—"}</span>
                                        {isTopField && iss.spoken_value && (
                                          <button
                                            onClick={() => handleResolveFieldAndRevalidate(fieldKey, iss.spoken_value, "confirmed")}
                                            disabled={loading}
                                            className="mt-1 px-2 py-1 rounded-md bg-[#0A0A0A] text-white text-[10px] font-medium"
                                          >
                                            Use Spoken
                                          </button>
                                        )}
                                      </div>
                                    </div>
                                  )}

                                  {isEditingThis ? (
                                    <div className="flex gap-1.5 pt-1">
                                      <input
                                        type="text"
                                        value={resolveValue}
                                        onChange={(e) => setResolveValue(e.target.value)}
                                        placeholder={isTopField ? "Enter corrected value..." : "Enter corrected date (YYYY-MM-DD)..."}
                                        className="flex-1 px-2.5 py-1.5 rounded-lg border border-[#0A0A0A] text-xs focus:outline-none"
                                        autoFocus
                                      />
                                      <button
                                        onClick={() => {
                                          if (isTopField) {
                                            handleResolveFieldAndRevalidate(fieldKey, resolveValue, "confirmed");
                                          } else if (vacIdx !== null) {
                                            handleResolveVaccineAndRevalidate(vacIdx, { date: resolveValue, status: "confirmed", confidence: 1.0 });
                                          }
                                        }}
                                        disabled={loading || !resolveValue.trim()}
                                        className="px-2.5 py-1.5 rounded-lg bg-[#0A0A0A] text-white text-[11px] font-medium disabled:opacity-35"
                                      >
                                        Save & Re-check
                                      </button>
                                      <button
                                        onClick={() => setResolvingKey(null)}
                                        className="px-2 py-1.5 rounded-lg border border-[#E5E5E5] text-[11px]"
                                      >
                                        Cancel
                                      </button>
                                    </div>
                                  ) : (
                                    <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                      {(isTopField || vacIdx !== null) && (
                                        <button
                                          onClick={() => {
                                            setResolvingKey(`issue-${idx}`);
                                            if (isTopField) {
                                              setResolveValue(visit.fields[fieldKey]?.value || "");
                                            } else if (vacIdx !== null) {
                                              setResolveValue(visit.vaccines?.[vacIdx]?.date || "");
                                            }
                                          }}
                                          className="px-2.5 py-1 rounded-lg border border-[#E5E5E5] hover:bg-neutral-100 text-[11px] font-medium flex items-center gap-1"
                                        >
                                          <Edit3 className="w-3 h-3" strokeWidth={1.5} /> Fix Value
                                        </button>
                                      )}
                                      {isTopField && visit.fields[fieldKey]?.value && (
                                        <button
                                          onClick={() => handleResolveFieldAndRevalidate(fieldKey, visit.fields[fieldKey].value, "confirmed")}
                                          disabled={loading}
                                          className="px-2.5 py-1 rounded-lg bg-[#0A0A0A] text-white text-[11px] font-medium flex items-center gap-1"
                                        >
                                          <Check className="w-3 h-3" strokeWidth={1.5} /> Confirm Current
                                        </button>
                                      )}
                                      {vacIdx !== null && (
                                        <button
                                          onClick={() => handleResolveVaccineAndRevalidate(vacIdx, { status: "confirmed", confidence: 1.0 })}
                                          disabled={loading}
                                          className="px-2.5 py-1 rounded-lg bg-[#0A0A0A] text-white text-[11px] font-medium flex items-center gap-1"
                                        >
                                          <Check className="w-3 h-3" strokeWidth={1.5} /> Confirm Vaccine
                                        </button>
                                      )}
                                      {isTopField && (
                                        <button
                                          onClick={() => handleResolveFieldAndRevalidate(fieldKey, visit.fields[fieldKey]?.value || null, "unreadable")}
                                          disabled={loading}
                                          className="px-2.5 py-1 rounded-lg border border-[#E5E5E5] text-neutral-600 hover:bg-neutral-100 text-[11px]"
                                        >
                                          Mark Unresolved
                                        </button>
                                      )}
                                    </div>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    ) : (
                      <p className="text-xs text-neutral-500">Tap "Run Rules" to evaluate all 12 checks.</p>
                    )}
                  </div>
                );
              })()}

              {/* 8. Escalation Check */}
              {visit.current_state === "escalation_check" && (
                <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
                        Clinical Authority Guard & Escalation Check
                      </h3>
                      <p className="text-xs text-neutral-500">
                        Refuses medical/dosage/schedule advice and flags verbatim evidence for the ANM or doctor.
                      </p>
                    </div>
                    <button
                      onClick={handleScanEscalations}
                      disabled={loading}
                      className="shrink-0 px-3 py-2 rounded-xl border border-[#0A0A0A] bg-white text-[#0A0A0A] hover:bg-neutral-100 text-xs font-medium flex items-center gap-1.5"
                    >
                      {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" strokeWidth={1.5} />}
                      Scan Visit Notes
                    </button>
                  </div>

                  <div className="p-3 rounded-xl bg-[#F7F7F7] border border-[#E5E5E5] text-[11px] text-neutral-600 space-y-1">
                    <div className="font-semibold text-[#0A0A0A]">Boundary Rules (Refuses & Escalates):</div>
                    <div>
                      Medicine/dosage ("give paracetamol?"), symptom severity ("is this fever serious?"), vaccine delay/eligibility, full-immunization verdicts, or diagnosis.
                    </div>
                  </div>

                  {scanSummary && (
                    <div className="px-3 py-2 rounded-xl border border-[#E5E5E5] bg-white text-xs text-neutral-700 flex items-center justify-between">
                      <span>
                        Scanned <b>{scanSummary.scanned_count}</b> recorded transcript(s) & note(s).
                      </span>
                      <span className="font-mono text-[11px]">
                        {scanSummary.newly_flagged > 0 ? `${scanSummary.newly_flagged} newly flagged` : "Scan complete"}
                      </span>
                    </div>
                  )}

                  <div className="space-y-2">
                    <textarea
                      rows={2}
                      value={guardQuery}
                      onChange={(e) => setGuardQuery(e.target.value)}
                      placeholder="Screen a caregiver question or symptom note (e.g. 'Baby has fever, give paracetamol?')..."
                      className="w-full p-3 rounded-xl border border-[#E5E5E5] bg-white text-xs focus:outline-none focus:border-[#0A0A0A]"
                    />
                    <button
                      onClick={handleAuthorityCheck}
                      disabled={loading || !guardQuery.trim()}
                      className="w-full py-2.5 rounded-xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-2 disabled:opacity-35"
                    >
                      <ShieldAlert className="w-4 h-4" strokeWidth={1.5} />
                      Run Authority Check
                    </button>
                  </div>

                  {guardLastResult && !guardLastResult.escalate && (
                    <div className="p-3 rounded-xl border border-[#E5E5E5] bg-white text-xs text-neutral-700 flex items-start gap-2">
                      <Check className="w-4 h-4 text-[#0A0A0A] shrink-0 mt-0.5" strokeWidth={1.75} />
                      <div>
                        <div className="font-semibold text-[#0A0A0A]">Clear — Documentation Only</div>
                        <div className="text-[11px] text-neutral-500">
                          "{guardLastResult.text}" does not request clinical advice.
                        </div>
                      </div>
                    </div>
                  )}

                  {(visit.escalations || []).length > 0 ? (
                    <div className="space-y-2 pt-2 border-t border-[#E5E5E5]">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
                        Flagged Escalations ({visit.escalations.length})
                      </div>
                      {visit.escalations.map((esc, i) => (
                        <div key={i} className="p-3 rounded-xl border border-rose-300 bg-rose-50/80 text-rose-950 text-xs space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold">{esc.reason || "Clinical boundary triggered"}</span>
                            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-rose-100 border border-rose-200">
                              {esc.detector || "guard"}
                            </span>
                          </div>
                          <div className="text-[11px]">Verbatim: "{esc.text}"</div>
                          <div className="text-[11px] font-medium">Reply: "{esc.reply}"</div>
                          {esc.evidence_link && (
                            <div className="text-[10px] font-mono text-rose-800">
                              Evidence: {esc.evidence_link}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="p-3 rounded-xl border border-[#E5E5E5] bg-white text-xs text-neutral-500">
                      No clinical authority escalations flagged for this visit.
                    </div>
                  )}
                </div>
              )}

              {/* 9. Dossier Sign-Off & Download */}
              {visit.current_state === "dossier_signoff" && (() => {
                const vr = visit.validation_report || {};
                const fieldEntries = Object.entries(visit.fields || {});
                const unresolvedFields = fieldEntries.filter(
                  ([, obj]) => obj && ["missing", "unreadable", "extracted_unconfirmed"].includes(obj.status)
                );
                const unresolvedVaccines = (visit.vaccines || []).filter(
                  (v) => v && ["missing", "unreadable", "extracted_unconfirmed"].includes(v.status)
                );
                return (
                  <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-5 space-y-4">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-base font-semibold tracking-tight text-[#0A0A0A]">
                          AshChecker Review Dossier & Sign-Off
                        </h3>
                        <p className="text-xs text-neutral-500 mt-0.5">
                          Review extracted evidence, conflicts, unresolved items, and escalations before signing off.
                        </p>
                      </div>
                      <StatusPill status={visit.signed_off ? "confirmed" : "extracted_unconfirmed"} />
                    </div>

                    {/* Dossier Header Summary */}
                    <div className="p-3.5 rounded-xl border border-[#E5E5E5] bg-white grid grid-cols-2 gap-2 text-xs">
                      <div>
                        <span className="text-[10px] uppercase text-neutral-400 block">Visit ID</span>
                        <span className="font-mono font-medium">{visit.visit_id}</span>
                      </div>
                      <div>
                        <span className="text-[10px] uppercase text-neutral-400 block">ASHA / Household</span>
                        <span className="font-medium">{visit.asha_id} • {visit.household_id || "—"}</span>
                      </div>
                      <div>
                        <span className="text-[10px] uppercase text-neutral-400 block">Visit Date & Language</span>
                        <span className="font-medium">{visit.fields?.visit_date?.value || "—"} • {visit.language || "—"}</span>
                      </div>
                      <div>
                        <span className="text-[10px] uppercase text-neutral-400 block">Child / DOB</span>
                        <span className="font-medium">{visit.fields?.child_name?.value || "—"} ({visit.fields?.dob?.value || "—"})</span>
                      </div>
                    </div>

                    {/* Extracted Fields & Vaccines Preview */}
                    <div className="space-y-1.5">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
                        Extracted Evidence ({fieldEntries.length} fields, {(visit.vaccines || []).length} vaccines)
                      </div>
                      <div className="rounded-xl border border-[#E5E5E5] bg-white divide-y divide-[#E5E5E5] text-xs">
                        {fieldEntries.map(([k, obj]) => (
                          <div key={k} className="px-3 py-2 flex items-center justify-between gap-2">
                            <div className="min-w-0">
                              <span className="font-medium text-[#0A0A0A]">{k}: </span>
                              <span className="text-neutral-700">{obj?.value || "—"}</span>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <SourceTag source={obj?.source} />
                              <StatusPill status={obj?.status} />
                            </div>
                          </div>
                        ))}
                        {(visit.vaccines || []).map((v, idx) => (
                          <div key={`v-${idx}`} className="px-3 py-2 flex items-center justify-between gap-2">
                            <div className="min-w-0">
                              <span className="font-medium text-[#0A0A0A]">
                                {v.name || "Unknown"} (Dose {v.dose ?? "?"}):{" "}
                              </span>
                              <span className="text-neutral-700 font-mono">{v.date || "unreadable"}</span>
                            </div>
                            <StatusPill status={v.status} />
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Validation & Unresolved Summary */}
                    <div className="grid grid-cols-3 gap-2 text-center">
                      <div className="p-2.5 rounded-xl border border-[#E5E5E5] bg-white">
                        <div className="text-[10px] uppercase text-neutral-400">Validation</div>
                        <div className="text-xs font-semibold mt-0.5">
                          {vr.passed ? "Passed" : `${vr.error_count || 0} Err / ${vr.warning_count || 0} Warn`}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-xl border border-[#E5E5E5] bg-white">
                        <div className="text-[10px] uppercase text-neutral-400">Unresolved</div>
                        <div className="text-xs font-semibold mt-0.5">
                          {unresolvedFields.length + unresolvedVaccines.length} item(s)
                        </div>
                      </div>
                      <div className="p-2.5 rounded-xl border border-[#E5E5E5] bg-white">
                        <div className="text-[10px] uppercase text-neutral-400">Escalations</div>
                        <div className="text-xs font-semibold mt-0.5">
                          {(visit.escalations || []).length} flagged
                        </div>
                      </div>
                    </div>

                    {/* Non-Clinical Disclaimer */}
                    <div className="p-3 rounded-xl border border-[#E5E5E5] bg-[#F7F7F7] text-[11px] text-neutral-600 leading-relaxed">
                      <b>Non-Clinical Disclaimer:</b> {taskPack?.non_clinical_disclaimer || "AshChecker is a documentation and verification assistant only. It does not provide medical advice, diagnosis, or immunization scheduling decisions."}
                    </div>

                    <textarea
                      rows={2}
                      value={ashaNote}
                      onChange={(e) => setAshaNote(e.target.value)}
                      placeholder="Optional ASHA sign-off note for ANM..."
                      className="w-full p-3 rounded-xl border border-[#E5E5E5] bg-white text-xs focus:outline-none focus:border-[#0A0A0A]"
                    />

                    <label className="flex items-start gap-2.5 p-3 rounded-xl border border-[#E5E5E5] bg-white cursor-pointer text-xs">
                      <input
                        type="checkbox"
                        checked={signoffConfirmed || Boolean(visit.signed_off)}
                        onChange={(e) => setSignoffConfirmed(e.target.checked)}
                        className="mt-0.5 h-4 w-4 accent-[#0A0A0A] rounded"
                      />
                      <span className="text-neutral-700">
                        I confirm that all recorded values have been reviewed and any remaining conflicts, missing items, or escalations are carried forward to the ANM.
                      </span>
                    </label>

                    <button
                      onClick={handleGenerateDossier}
                      disabled={loading || (!signoffConfirmed && !visit.signed_off)}
                      className="w-full py-3 rounded-2xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-2 hover:bg-neutral-800 disabled:opacity-35"
                    >
                      {loading ? <Loader2 className="w-4 h-4 animate-spin" strokeWidth={1.5} /> : <FileText className="w-4 h-4" strokeWidth={1.5} />}
                      {visit.signed_off ? "Regenerate Signed Dossier" : "Sign Off & Generate Dossier"}
                    </button>

                    {visit.dossier_paths && (
                      <div className="space-y-2 pt-1">
                        <div className="text-[11px] text-neutral-600 flex items-center gap-1.5">
                          <Check className="w-3.5 h-3.5 text-[#0A0A0A]" strokeWidth={1.75} />
                          Dossier generated {visit.signed_off_at ? `at ${new Date(visit.signed_off_at).toLocaleString()}` : ""}.
                        </div>
                        <div className="grid grid-cols-2 gap-2.5">
                          <button
                            type="button"
                            onClick={() => handleDownloadDossier("json")}
                            className="py-3 px-3 rounded-2xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-1.5 hover:bg-neutral-800 cursor-pointer"
                          >
                            <Download className="w-4 h-4" strokeWidth={1.5} /> JSON Dossier
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDownloadDossier("pdf")}
                            className="py-3 px-3 rounded-2xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-1.5 hover:bg-neutral-800 cursor-pointer"
                          >
                            <Download className="w-4 h-4" strokeWidth={1.5} /> PDF Dossier
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })()}
            </>
          );
        })()}
      </main>

      {/* Floating Glass Bottom Action Bar */}
      {visit && states.length > 0 && (
        <footer className="fixed bottom-3 left-1/2 -translate-x-1/2 w-[calc(100%-2rem)] max-w-xl z-30 bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl px-3 py-2.5 flex items-center justify-between gap-2">
          <button
            onClick={() => currentIdx > 0 && goToState(states[currentIdx - 1].id)}
            disabled={loading || currentIdx === 0}
            className="px-3.5 py-2 rounded-xl border border-[#E5E5E5] bg-white text-xs font-medium text-[#0A0A0A] flex items-center gap-1 disabled:opacity-35"
          >
            <ChevronLeft className="w-4 h-4" strokeWidth={1.5} /> Back
          </button>

          <button
            onClick={() => setShowVoiceModal((v) => !v)}
            className="w-10 h-10 rounded-full bg-[#0A0A0A] text-white flex items-center justify-center shadow-sm hover:scale-105 transition shrink-0"
            title="Voice Recorder"
          >
            <Mic className="w-4 h-4" strokeWidth={1.5} />
          </button>

          <button
            onClick={() => currentIdx < states.length - 1 && goToState(states[currentIdx + 1].id)}
            disabled={loading || currentIdx >= states.length - 1}
            className="flex-1 py-2 px-3.5 rounded-xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-1 disabled:opacity-35"
          >
            Next: {states[currentIdx + 1]?.label || "Done"} <ChevronRight className="w-4 h-4" strokeWidth={1.5} />
          </button>
        </footer>
      )}
    </div>
  );
}
