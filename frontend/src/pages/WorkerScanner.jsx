import { useEffect, useRef, useState } from "react";
import jsQR from "jsqr";
import { Camera, CheckCircle2, XCircle, QrCode, RefreshCw } from "lucide-react";
import { Badge, PageHeader, Spinner, statusTone } from "../components/ui";
import { api, apiJson, formatStamp, titleCase } from "../services/api";

export default function WorkerScanner() {
  const [mode, setMode] = useState("entry"); // entry | exit
  const [scanning, setScanning] = useState(false);
  const [manualToken, setManualToken] = useState("");
  const [verified, setVerified] = useState(null);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");
  const [history, setHistory] = useState([]);
  const [loadingHist, setLoadingHist] = useState(true);

  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const streamRef = useRef(null);
  const rafRef = useRef(0);

  const loadHistory = async () => {
    setLoadingHist(true);
    try {
      const res = await api("/api/attendance/me");
      setHistory(res.history || []);
    } catch {
      /* ignore */
    } finally {
      setLoadingHist(false);
    }
  };

  useEffect(() => {
    loadHistory();
    return () => stopCamera();
  }, []);

  const stopCamera = () => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setScanning(false);
  };

  const handleTokenDetected = async (rawText) => {
    stopCamera();
    let token = String(rawText || "").trim();
    if (token.includes("token=")) {
      try {
        const u = new URL(token);
        token = u.searchParams.get("token") || token;
      } catch {
        /* use raw */
      }
    }
    if (!token) return;
    setErr("");
    setResult(null);
    setVerified(null);
    try {
      const res = await apiJson("/api/qr/scan/verify", "POST", { token, session_type: mode });
      setVerified({ ...res, token });
    } catch (ex) {
      setResult({ ok: false, title: `${mode.toUpperCase()} DENIED`, message: ex.message });
      await loadHistory();
    }
  };

  const startCamera = async () => {
    setErr("");
    setResult(null);
    setVerified(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      streamRef.current = stream;
      setScanning(true);
      setTimeout(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          videoRef.current.play().catch(() => {});
          scanLoop();
        }
      }, 100);
    } catch (ex) {
      setErr("Camera access unavailable or denied. Use the fallback token input or upload a QR image below.");
    }
  };

  const scanLoop = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !streamRef.current) return;
    if (video.readyState === video.HAVE_ENOUGH_DATA) {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const decoded = jsQR(imageData.data, imageData.width, imageData.height, { inversionAttempts: "dontInvert" });
      if (decoded?.data) {
        handleTokenDetected(decoded.data);
        return;
      }
    }
    rafRef.current = requestAnimationFrame(scanLoop);
  };

  const handleImageUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = img.width;
      canvas.height = img.height;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0);
      const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const decoded = jsQR(imageData.data, imageData.width, imageData.height);
      if (decoded?.data) {
        handleTokenDetected(decoded.data);
      } else {
        setErr("Could not detect a QR code in that image.");
      }
    };
    img.src = URL.createObjectURL(file);
  };

  const confirmScan = async () => {
    if (!verified) return;
    setErr("");
    try {
      const res = await apiJson("/api/qr/scan/confirm", "POST", {
        token: verified.token,
        session_type: mode,
      });
      setVerified(null);
      setResult({
        ok: true,
        title: mode === "entry" ? "ENTRY SUCCESSFUL" : "EXIT SUCCESSFUL",
        message: res.message,
        site_name: res.site_name,
        timestamp: res.entry_time || res.exit_time,
      });
      await loadHistory();
    } catch (ex) {
      setVerified(null);
      setResult({ ok: false, title: `${mode.toUpperCase()} DENIED`, message: ex.message });
      await loadHistory();
    }
  };

  return (
    <div className="max-w-2xl mx-auto">
      <PageHeader
        title="QR Site Entry & Exit Scanner"
        subtitle="Scan the Supervisor's Entry or Exit QR code at the construction gate."
      />

      <div className="grid grid-cols-2 gap-3 mb-5">
        <button
          type="button"
          onClick={() => { setMode("entry"); setResult(null); setVerified(null); }}
          className={`py-4 rounded-xl font-semibold text-sm border-2 transition ${
            mode === "entry" ? "border-mint-600 bg-mint-50 text-mint-800" : "border-slate-200 bg-white text-slate-600"
          }`}
        >
          SCAN QR TO ENTER
        </button>
        <button
          type="button"
          onClick={() => { setMode("exit"); setResult(null); setVerified(null); }}
          className={`py-4 rounded-xl font-semibold text-sm border-2 transition ${
            mode === "exit" ? "border-navy-800 bg-navy-50 text-navy-900" : "border-slate-200 bg-white text-slate-600"
          }`}
        >
          SCAN QR TO EXIT
        </button>
      </div>

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}

      {result && (
        <div className={`mb-5 rounded-2xl p-6 border-2 ${result.ok ? "border-emerald-400 bg-emerald-50 text-emerald-900" : "border-rose-400 bg-rose-50 text-rose-900"}`}>
          <div className="flex items-center gap-3">
            {result.ok ? <CheckCircle2 className="w-9 h-9 text-emerald-600 shrink-0" /> : <XCircle className="w-9 h-9 text-rose-600 shrink-0" />}
            <div>
              <div className="text-lg font-bold">{result.title}</div>
              <div className="text-sm">{result.message}</div>
              {result.site_name && <div className="text-xs mt-1 font-medium">Site: {result.site_name} · {formatStamp(result.timestamp)}</div>}
            </div>
          </div>
        </div>
      )}

      {verified && (
        <div className="mb-5 card p-5 border-2 border-mint-500 space-y-3">
          <div className="text-sm font-bold text-navy-900 uppercase">Confirm Site {titleCase(mode)}</div>
          <div className="text-lg font-semibold text-slate-900">{verified.site?.name}</div>
          <div className="text-xs text-slate-600">
            Site status: <Badge tone="green">{titleCase(verified.site?.entry_status)}</Badge> · Approved routes: {verified.approved_routes_count}
          </div>
          {verified.site?.safety_announcements && (
            <div className="rounded-lg bg-amber-50 border border-amber-200 p-3 text-xs text-amber-900">
              <span className="font-semibold">Safety notice: </span>{verified.site.safety_announcements}
            </div>
          )}
          <div className="flex gap-2 pt-2">
            <button type="button" className="btn-primary flex-1 justify-center py-3" onClick={confirmScan}>
              Confirm {titleCase(mode)}
            </button>
            <button type="button" className="btn-ghost" onClick={() => setVerified(null)}>Cancel</button>
          </div>
        </div>
      )}

      <div className="card p-5 space-y-4 mb-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-semibold text-slate-900 flex items-center gap-2">
            <Camera className="w-4 h-4 text-mint-700" /> Live Mobile Camera Scanner
          </div>
          {!scanning ? (
            <button type="button" className="btn-primary" onClick={startCamera}>
              <QrCode className="w-4 h-4" /> Start Camera
            </button>
          ) : (
            <button type="button" className="btn-danger" onClick={stopCamera}>Stop Camera</button>
          )}
        </div>

        {scanning && (
          <div className="rounded-xl overflow-hidden bg-slate-950 relative">
            <video ref={videoRef} playsInline muted className="w-full max-h-80 object-cover" />
            <canvas ref={canvasRef} className="hidden" />
          </div>
        )}

        <div className="border-t border-slate-100 pt-4 space-y-3">
          <div className="text-xs font-semibold uppercase text-slate-500">Or upload QR screenshot / paste fallback token</div>
          <input type="file" accept="image/*" className="text-xs text-slate-600" onChange={handleImageUpload} />
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleTokenDetected(manualToken);
            }}
            className="flex gap-2"
          >
            <input
              className="field flex-1 font-mono text-xs"
              placeholder="Paste QR token here if camera is unavailable..."
              value={manualToken}
              onChange={(e) => setManualToken(e.target.value)}
            />
            <button type="submit" className="btn-navy">Verify</button>
          </form>
        </div>
      </div>

      <div className="card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
          <span className="font-semibold text-slate-900">My Entry & Exit History</span>
          <button type="button" className="btn-ghost py-1 px-2 text-xs" onClick={loadHistory}>
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>
        {loadingHist ? (
          <div className="p-6 flex justify-center"><Spinner /></div>
        ) : (
          <table className="data">
            <thead>
              <tr>
                <th>Site</th>
                <th>Status</th>
                <th>Entry</th>
                <th>Exit</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.id}>
                  <td className="font-medium">{h.site_name}</td>
                  <td><Badge tone={statusTone(h.status)}>{titleCase(h.status)}</Badge></td>
                  <td className="text-xs">{formatStamp(h.entry_time || h.created_at)}</td>
                  <td className="text-xs">{h.exit_time ? formatStamp(h.exit_time) : "—"}</td>
                  <td className="text-xs text-rose-700">{h.rejection_reason || "—"}</td>
                </tr>
              ))}
              {!history.length && (
                <tr><td colSpan={5} className="text-center py-6 text-slate-500">No entry or exit records yet.</td></tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
