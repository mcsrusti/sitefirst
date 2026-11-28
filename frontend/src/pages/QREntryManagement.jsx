import { useEffect, useState } from "react";
import { QrCode, RefreshCw, Ban, Download, ShieldCheck, Clock, Users } from "lucide-react";
import { Badge, PageHeader, Spinner, Stat, statusTone } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api, apiJson, downloadBlob, formatStamp, titleCase } from "../services/api";

function Countdown({ expiresAt }) {
  const [label, setLabel] = useState("");
  useEffect(() => {
    const tick = () => {
      if (!expiresAt) return setLabel("");
      const diff = Math.max(0, Math.floor((new Date(expiresAt).getTime() - Date.now()) / 1000));
      if (diff <= 0) return setLabel("Expired");
      const m = Math.floor(diff / 60);
      const s = diff % 60;
      setLabel(`${m}m ${String(s).padStart(2, "0")}s remaining`);
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [expiresAt]);
  return <span className="font-mono text-xs text-slate-600">{label}</span>;
}

export default function QREntryManagement() {
  const { sites, activeSiteId, setActiveSiteId } = useAppState();
  const [sessions, setSessions] = useState([]);
  const [attendance, setAttendance] = useState(null);
  const [workers, setWorkers] = useState([]);
  const [duration, setDuration] = useState(120);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");
  const [overrideWorkerId, setOverrideWorkerId] = useState("");
  const [overrideReason, setOverrideReason] = useState("");
  const [imgBust, setImgBust] = useState(Date.now());

  const selectedSite = sites.find((s) => s.id === activeSiteId);

  const load = async () => {
    if (!activeSiteId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setErr("");
    try {
      const [qrRes, attRes, teamRes] = await Promise.all([
        api(`/api/qr/sessions?site_id=${activeSiteId}`),
        api(`/api/attendance?site_id=${activeSiteId}`),
        api(`/api/sites/${activeSiteId}/members`).catch(() => ({ members: [] })),
      ]);
      setSessions(qrRes.sessions || []);
      setAttendance(attRes);
      setWorkers((teamRes.members || []).filter((m) => m.assigned_role === "worker" || m.account_role === "worker"));
      setImgBust(Date.now());
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [activeSiteId]);

  const generate = async (sessionType, regenerate = false) => {
    if (!activeSiteId) return;
    setBusy(true);
    setErr("");
    setOk("");
    try {
      await apiJson("/api/qr/sessions", "POST", {
        site_id: activeSiteId,
        session_type: sessionType,
        duration_minutes: Number(duration) || 120,
        regenerate,
      });
      setOk(`Generated ${sessionType.toUpperCase()} QR code for ${selectedSite?.name}.`);
      await load();
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (sessionId) => {
    setErr("");
    setOk("");
    try {
      await apiJson(`/api/qr/sessions/${sessionId}/revoke`, "POST", {});
      setOk("QR session revoked.");
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const handleOverride = async (e) => {
    e.preventDefault();
    if (!overrideWorkerId || !overrideReason.trim()) return;
    setErr("");
    setOk("");
    try {
      await apiJson("/api/qr/override-entry", "POST", {
        site_id: activeSiteId,
        worker_id: Number(overrideWorkerId),
        reason: overrideReason.trim(),
      });
      setOk("Manual supervisor entry override recorded.");
      setOverrideReason("");
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const activeEntry = sessions.find((s) => s.session_type === "entry" && s.effective_status === "active");
  const activeExit = sessions.find((s) => s.session_type === "exit" && s.effective_status === "active");

  return (
    <div>
      <PageHeader
        title="QR Entry Management"
        subtitle="Display time-limited Entry and Exit QR codes at the gate for workers to scan on their mobile devices."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select className="field w-56" value={activeSiteId || ""} onChange={(e) => setActiveSiteId(Number(e.target.value))}>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
            <button type="button" className="btn-ghost" onClick={load}>
              <RefreshCw className="w-4 h-4" /> Refresh
            </button>
            <button type="button" className="btn-ghost" onClick={() => downloadBlob(`/api/reports/attendance/csv?site_id=${activeSiteId}`, "attendance.csv")}>
              <Download className="w-4 h-4" /> CSV
            </button>
            <button type="button" className="btn-navy" onClick={() => downloadBlob(`/api/reports/attendance/pdf?site_id=${activeSiteId}`, "attendance.pdf")}>
              <Download className="w-4 h-4" /> PDF
            </button>
          </div>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}
      {ok && <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800">{ok}</div>}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-5">
        <Stat label="Site Gate Status" value={titleCase(selectedSite?.entry_status || "open")} hint={selectedSite?.restriction_reason || "Normal entry operations"} />
        <Stat label="Workers Inside Now" value={attendance?.summary?.workers_inside ?? 0} hint="Checked in and not exited" />
        <Stat label="Entries Today" value={attendance?.summary?.entries_today ?? 0} hint="Accepted site entries" />
        <Stat label="Exits / Rejected" value={`${attendance?.summary?.exits_today ?? 0} / ${attendance?.summary?.rejected_today ?? 0}`} hint="Exits today / blocked scans" />
      </div>

      <div className="card p-4 mb-5 flex flex-wrap items-center gap-3 justify-between">
        <div className="flex items-center gap-3">
          <label className="text-xs font-semibold uppercase text-slate-500">QR Validity (minutes)</label>
          <select className="field w-40" value={duration} onChange={(e) => setDuration(Number(e.target.value))}>
            <option value={30}>30 minutes</option>
            <option value={60}>60 minutes</option>
            <option value={120}>2 hours</option>
            <option value={480}>8-hour shift</option>
            <option value={720}>12-hour shift</option>
          </select>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-primary" disabled={busy || !activeSiteId} onClick={() => generate("entry", Boolean(activeEntry))}>
            <QrCode className="w-4 h-4" /> {activeEntry ? "Regenerate Entry QR" : "Generate Entry QR"}
          </button>
          <button type="button" className="btn-navy" disabled={busy || !activeSiteId} onClick={() => generate("exit", Boolean(activeExit))}>
            <QrCode className="w-4 h-4" /> {activeExit ? "Regenerate Exit QR" : "Generate Exit QR"}
          </button>
        </div>
      </div>

      {loading ? (
        <div className="p-8 flex justify-center"><Spinner /></div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 mb-6">
          {[
            { title: "SITE ENTRY QR CODE", type: "entry", session: activeEntry, tone: "border-emerald-300 bg-emerald-50/40" },
            { title: "SITE EXIT QR CODE", type: "exit", session: activeExit, tone: "border-navy-200 bg-slate-50/60" },
          ].map((card) => (
            <div key={card.type} className={`card p-6 border-2 ${card.tone} flex flex-col items-center text-center`}>
              <div className="flex items-center justify-between w-full mb-3">
                <span className="text-xs font-bold tracking-wider text-navy-900">{card.title}</span>
                <Badge tone={card.session ? "green" : "slate"}>{card.session ? "ACTIVE" : "NONE ACTIVE"}</Badge>
              </div>
              <div className="text-base font-semibold text-slate-900 mb-1">{selectedSite?.name}</div>
              {card.session ? (
                <>
                  <div className="my-4 p-3 bg-white rounded-2xl border border-slate-200 shadow-sm">
                    <img
                      src={`/api/qr/sessions/${card.session.id}/image?t=${imgBust}`}
                      alt={`${card.type} QR`}
                      className="w-64 h-64 object-contain"
                    />
                  </div>
                  <div className="flex items-center gap-2 text-xs text-slate-600 mb-2">
                    <Clock className="w-3.5 h-3.5" /> Expires {formatStamp(card.session.expires_at)} · <Countdown expiresAt={card.session.expires_at} />
                  </div>
                  {card.session.token && (
                    <div className="w-full mb-3 px-3 py-2 bg-white rounded-lg border border-slate-200 text-[11px] font-mono text-slate-600 break-all">
                      Fallback token: {card.session.token}
                    </div>
                  )}
                  <div className="flex gap-2">
                    <button type="button" className="btn-ghost text-xs" onClick={() => generate(card.type, true)}>
                      Regenerate
                    </button>
                    <button type="button" className="btn-danger text-xs" onClick={() => revoke(card.session.id)}>
                      <Ban className="w-3.5 h-3.5" /> Revoke QR
                    </button>
                  </div>
                </>
              ) : (
                <div className="py-12 space-y-3">
                  <p className="text-sm text-slate-500">No active {card.type} QR code for this site.</p>
                  <button type="button" className="btn-primary" onClick={() => generate(card.type, false)}>
                    Generate {titleCase(card.type)} QR
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {selectedSite?.entry_status === "restricted" && selectedSite?.allow_supervisor_override && (
        <form onSubmit={handleOverride} className="card p-5 mb-5 border-amber-200 bg-amber-50/40">
          <div className="font-semibold text-slate-900 mb-2 flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-amber-700" /> Supervisor Manual Entry Override (Site Restricted)
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <select className="field" value={overrideWorkerId} onChange={(e) => setOverrideWorkerId(e.target.value)} required>
              <option value="">Select assigned worker...</option>
              {workers.map((w) => (
                <option key={w.user_id} value={w.user_id}>{w.full_name} ({w.email})</option>
              ))}
            </select>
            <input
              className="field md:col-span-2"
              placeholder="Override safety justification (logged to audit log)"
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              required
            />
          </div>
          <button type="submit" className="btn-navy mt-3">Authorize & Check In Worker</button>
        </form>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 font-semibold text-slate-900 flex items-center gap-2">
            <Users className="w-4 h-4 text-mint-700" /> Workers Currently Inside ({attendance?.inside?.length || 0})
          </div>
          <table className="data">
            <thead>
              <tr>
                <th>Worker</th>
                <th>Entry Time</th>
                <th>Method</th>
              </tr>
            </thead>
            <tbody>
              {(attendance?.inside || []).map((w) => (
                <tr key={w.id}>
                  <td className="font-medium text-slate-900">{w.worker_name}<div className="text-xs text-slate-400">{w.worker_email}</div></td>
                  <td className="text-xs text-slate-600">{formatStamp(w.entry_time)}</td>
                  <td><Badge tone="green">{titleCase(w.entry_method)}</Badge></td>
                </tr>
              ))}
              {!(attendance?.inside || []).length && (
                <tr><td colSpan={3} className="text-center py-6 text-slate-500">No workers currently checked in.</td></tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 font-semibold text-slate-900">Recent & Rejected Scans</div>
          <table className="data">
            <thead>
              <tr>
                <th>Worker</th>
                <th>Status</th>
                <th>Time</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {(attendance?.logs || []).slice(0, 12).map((l) => (
                <tr key={l.id}>
                  <td className="font-medium text-slate-900">{l.worker_name}</td>
                  <td><Badge tone={statusTone(l.status)}>{titleCase(l.status)}</Badge></td>
                  <td className="text-xs text-slate-500">{formatStamp(l.entry_time || l.created_at)}</td>
                  <td className="text-xs text-rose-700">{l.rejection_reason || (l.exit_time ? `Exited ${formatStamp(l.exit_time)}` : "Inside")}</td>
                </tr>
              ))}
              {!(attendance?.logs || []).length && (
                <tr><td colSpan={4} className="text-center py-6 text-slate-500">No scan activity recorded yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
