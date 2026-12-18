import React, { useState } from "react";
import { AlertCircle, Camera, Loader2, RefreshCw, Upload } from "lucide-react";
import { analyzeImageBlur } from "../utils/blurCheck";

export default function CardCapture({ onUploadFile, loading }) {
  const [pendingFile, setPendingFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [blurInfo, setBlurInfo] = useState(null);
  const [checking, setChecking] = useState(false);

  const handleFileSelect = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setChecking(true);
    setBlurInfo(null);
    setPendingFile(file);
    setPreviewUrl(URL.createObjectURL(file));

    try {
      const result = await analyzeImageBlur(file);
      setBlurInfo(result);
      if (!result.isBlurred) {
        await onUploadFile(file);
      }
    } catch {
      // If browser cannot decode image, allow upload
      await onUploadFile(file);
    } finally {
      setChecking(false);
    }
  };

  const handleOverride = async () => {
    if (!pendingFile) return;
    await onUploadFile(pendingFile);
  };

  const handleRetake = () => {
    setPendingFile(null);
    setBlurInfo(null);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(null);
  };

  return (
    <div className="bg-white/70 backdrop-blur-xl border border-black/10 shadow-sm rounded-2xl p-4 space-y-4">
      <div>
        <h3 className="text-sm font-semibold tracking-tight text-[#0A0A0A]">
          Immunization Card Capture
        </h3>
        <p className="text-xs text-neutral-500 mt-0.5">
          Client-side Laplacian blur check runs before Groq Vision extraction.
        </p>
      </div>

      <label className="w-full py-7 px-4 rounded-2xl border border-dashed border-black/20 bg-[#F7F7F7]/80 hover:bg-neutral-100 transition flex flex-col items-center justify-center gap-2 cursor-pointer">
        <div className="flex items-center gap-2 text-[#0A0A0A]">
          {checking || loading ? (
            <Loader2 className="w-5 h-5 animate-spin" strokeWidth={1.5} />
          ) : (
            <>
              <Camera className="w-5 h-5" strokeWidth={1.5} />
              <Upload className="w-5 h-5" strokeWidth={1.5} />
            </>
          )}
        </div>
        <span className="text-xs font-medium text-[#0A0A0A]">
          {checking
            ? "Checking image sharpness..."
            : loading
            ? "Extracting card via Qwen Vision..."
            : "Tap to capture or upload MCP card"}
        </span>
        <input
          type="file"
          accept="image/*"
          capture="environment"
          onChange={handleFileSelect}
          className="hidden"
          disabled={checking || loading}
        />
      </label>

      {blurInfo && blurInfo.isBlurred && (
        <div className="p-3.5 rounded-2xl border border-black/20 bg-white space-y-3">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="w-4 h-4 text-[#0A0A0A] shrink-0 mt-0.5" strokeWidth={1.75} />
            <div className="space-y-0.5">
              <div className="text-xs font-semibold text-[#0A0A0A]">
                Photo is blurred — please retake
              </div>
              <div className="text-[11px] text-neutral-500">
                Laplacian variance: {blurInfo.variance} (minimum required: {blurInfo.threshold})
              </div>
            </div>
          </div>

          {previewUrl && (
            <img
              src={previewUrl}
              alt="Blurred preview"
              className="w-full max-h-44 object-contain rounded-xl border border-[#E5E5E5] opacity-80"
            />
          )}

          <div className="flex items-center gap-2">
            <button
              onClick={handleRetake}
              className="flex-1 py-2 px-3 rounded-xl bg-[#0A0A0A] text-white text-xs font-medium flex items-center justify-center gap-1.5"
            >
              <RefreshCw className="w-3.5 h-3.5" strokeWidth={1.5} /> Retake Photo
            </button>
            <button
              onClick={handleOverride}
              disabled={loading}
              className="py-2 px-3 rounded-xl border border-[#E5E5E5] bg-white text-neutral-600 hover:text-[#0A0A0A] text-[11px] font-medium"
            >
              Override (Testing)
            </button>
          </div>
        </div>
      )}

      {blurInfo && !blurInfo.isBlurred && (
        <div className="text-[11px] text-neutral-500 flex items-center justify-between px-1">
          <span>Sharpness check passed</span>
          <span className="font-mono">variance {blurInfo.variance}</span>
        </div>
      )}
    </div>
  );
}
