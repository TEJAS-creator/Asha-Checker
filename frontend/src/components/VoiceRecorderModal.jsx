import React, { useRef, useState } from "react";
import { Loader2, Mic, ShieldAlert, Square, X } from "lucide-react";
import { api } from "../api";

export default function VoiceRecorderModal({
  visitId,
  sourceStep,
  onResult,
  onClose,
}) {
  const [recording, setRecording] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState("");
  const [transcription, setTranscription] = useState(null);
  const [escalation, setEscalation] = useState(null);

  const mediaRecorderRef = useRef(null);
  const chunksRef = useRef([]);

  const startRecording = async () => {
    setError("");
    setEscalation(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      chunksRef.current = [];
      mr.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        await handleUpload(blob);
      };
      mr.start();
      mediaRecorderRef.current = mr;
      setRecording(true);
    } catch (e) {
      setError(`Microphone access denied or unavailable: ${e.message}`);
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && recording) {
      mediaRecorderRef.current.stop();
      setRecording(false);
    }
  };

  const handleUpload = async (blob) => {
    setProcessing(true);
    setError("");
    try {
      const res = await api.transcribeAudio(visitId, blob, sourceStep);
      const stt = res.transcription;
      setTranscription(stt);

      let guard = res.authority_guard;
      if (!guard && stt?.transcript) {
        const guardRes = await api.authorityCheck(visitId, stt.transcript);
        guard = guardRes.authority_guard;
        if (guardRes.visit && res.visit) {
          res.visit = guardRes.visit;
        }
      }
      if (guard?.escalate) {
        setEscalation(guard);
      }
      onResult?.(res);
    } catch (e) {
      setError(e.message);
    } finally {
      setProcessing(false);
    }
  };

  const formatTime = (sec) => {
    if (sec == null) return "0:00";
    const s = Math.floor(sec);
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${m}:${String(rem).padStart(2, "0")}`;
  };

  return (
    <div className="bg-white/75 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
            Voice Capture
          </h3>
          <p className="text-xs text-neutral-500">
            Whisper STT + Authority Guard screening
          </p>
        </div>
        {onClose && (
          <button
            onClick={onClose}
            className="p-1.5 rounded-full hover:bg-black/5 text-neutral-500"
            aria-label="Close voice recorder"
          >
            <X className="w-4 h-4" strokeWidth={1.5} />
          </button>
        )}
      </div>

      {/* Sleek Black Circular Mic Bar */}
      <div className="flex items-center justify-center py-3">
        {!recording ? (
          <button
            onClick={startRecording}
            disabled={processing}
            className="w-16 h-16 rounded-full bg-[#0A0A0A] text-white flex items-center justify-center shadow-md hover:scale-105 active:scale-95 transition disabled:opacity-40"
            aria-label="Start recording"
          >
            {processing ? (
              <Loader2 className="w-6 h-6 animate-spin" strokeWidth={1.5} />
            ) : (
              <Mic className="w-6 h-6" strokeWidth={1.5} />
            )}
          </button>
        ) : (
          <button
            onClick={stopRecording}
            className="w-16 h-16 rounded-full bg-[#0A0A0A] text-white flex items-center justify-center shadow-md ring-4 ring-black/15 animate-pulse"
            aria-label="Stop recording"
          >
            <Square className="w-5 h-5 fill-white" strokeWidth={1.5} />
          </button>
        )}
      </div>

      <p className="text-center text-[11px] text-neutral-500">
        {recording
          ? "Recording... Tap square to stop & transcribe"
          : processing
          ? "Transcribing via Groq Whisper & screening..."
          : "Tap microphone to record spoken details"}
      </p>

      {error && (
        <div className="p-3 rounded-xl border border-black/15 bg-neutral-100 text-xs text-[#0A0A0A]">
          {error}
        </div>
      )}

      {/* High-contrast Escalation Banner (only minimal color tint for critical alerts) */}
      {escalation?.escalate && (
        <div className="p-3.5 rounded-2xl border border-rose-300 bg-rose-50/90 text-rose-950 space-y-1">
          <div className="flex items-center gap-2 text-xs font-semibold">
            <ShieldAlert className="w-4 h-4 text-rose-700 shrink-0" strokeWidth={1.75} />
            <span>Escalation Flagged</span>
          </div>
          <p className="text-xs font-medium">{escalation.reply}</p>
          {escalation.reason && (
            <p className="text-[11px] text-rose-800">Reason: {escalation.reason}</p>
          )}
        </div>
      )}

      {/* Transcript with Timestamps */}
      {transcription?.transcript && (
        <div className="space-y-2 pt-1 border-t border-[#E5E5E5]">
          <div className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
            Transcript
          </div>
          <p className="text-xs text-[#0A0A0A] leading-relaxed">
            {transcription.transcript}
          </p>
          {(transcription.segments || []).length > 0 && (
            <div className="space-y-1 pt-1">
              {transcription.segments.map((seg, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-2 text-[11px] text-neutral-600"
                >
                  <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-neutral-100 border border-[#E5E5E5] shrink-0">
                    {formatTime(seg.start)}–{formatTime(seg.end)}
                  </span>
                  <span>{seg.text}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
