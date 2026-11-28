import { useEffect, useState } from "react";
import { AlertTriangle, Camera, RefreshCw } from "lucide-react";
import { Badge, PageHeader, Spinner, statusTone } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api, formatStamp, titleCase } from "../services/api";

export default function WorkerHazardReport() {
  const { sites, activeSiteId } = useAppState();
  const [siteId, setSiteId] = useState(activeSiteId || "");
  const [title, setTitle] = useState("");
  const [severity, setSeverity] = useState("medium");
  const [description, setDescription] = useState("");
  const [photo, setPhoto] = useState(null);
  const [hazards, setHazards] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  useEffect(() => {
    if (!siteId && activeSiteId) setSiteId(activeSiteId);
  }, [activeSiteId]);

  const load = async () => {
    setLoading(true);
    try {
      const qs = siteId ? `?site_id=${siteId}` : "";
      const res = await api(`/api/hazards${qs}`);
      setHazards(res.hazards || []);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [siteId]);

  const submit = async (e) => {
    e.preventDefault();
    if (!siteId || !title.trim()) return;
    setBusy(true);
    setErr("");
    setOk("");
    try {
      const fd = new FormData();
      fd.append("site_id", String(siteId));
      fd.append("title", title.trim());
      fd.append("severity", severity);
      fd.append("description", description.trim());
      if (photo) fd.append("evidence", photo);
      const res = await fetch("/api/hazards", { method: "POST", body: fd, credentials: "include" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "Failed to submit hazard report");
      setOk("Hazard report submitted. Safety officers and supervisors have been notified.");
      setTitle("");
      setDescription("");
      setPhoto(null);
      await load();
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-3xl mx-auto">
      <PageHeader
        title="Report Site Hazard"
        subtitle="Submit newly observed obstructions, vehicle conflicts, or safety issues with photo proof."
        actions={
          <button type="button" className="btn-ghost" onClick={load}>
            <RefreshCw className="w-4 h-4" /> Refresh
          </button>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}
      {ok && <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800">{ok}</div>}

      <form onSubmit={submit} className="card p-5 space-y-4 mb-6">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="label">Construction site</label>
            <select className="field" value={siteId} onChange={(e) => setSiteId(e.target.value)} required>
              <option value="">Select site...</option>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="label">Severity</label>
            <select className="field" value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
            </select>
          </div>
        </div>
        <div>
          <label className="label">Hazard title / location</label>
          <input className="field" required placeholder="e.g., Loose scaffolding near East Walkway" value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div>
          <label className="label">Description</label>
          <textarea className="field" rows={3} placeholder="Describe what workers need to avoid or check..." value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <div>
          <label className="label flex items-center gap-1.5"><Camera className="w-3.5 h-3.5" /> Photo proof (optional)</label>
          <input type="file" accept="image/*" className="text-xs text-slate-600" onChange={(e) => setPhoto(e.target.files?.[0] || null)} />
        </div>
        <button type="submit" className="btn-primary w-full sm:w-auto" disabled={busy}>
          <AlertTriangle className="w-4 h-4" /> {busy ? "Submitting..." : "Submit Hazard Report"}
        </button>
      </form>

      <div className="card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-100 font-semibold text-slate-900">Reported Hazards</div>
        {loading ? (
          <div className="p-6 flex justify-center"><Spinner /></div>
        ) : (
          <table className="data">
            <thead>
              <tr>
                <th>Title</th>
                <th>Severity</th>
                <th>Status</th>
                <th>Reported</th>
                <th>Photo</th>
              </tr>
            </thead>
            <tbody>
              {hazards.map((h) => (
                <tr key={h.id}>
                  <td>
                    <div className="font-medium text-slate-900">{h.title}</div>
                    {h.description && <div className="text-xs text-slate-500">{h.description}</div>}
                  </td>
                  <td><Badge tone={h.severity === "high" ? "rose" : "amber"}>{titleCase(h.severity)}</Badge></td>
                  <td><Badge tone={statusTone(h.status)}>{titleCase(h.status)}</Badge></td>
                  <td className="text-xs text-slate-500">{formatStamp(h.created_at)}</td>
                  <td className="text-xs">
                    {h.evidence_url ? (
                      <a href={h.evidence_url} target="_blank" rel="noreferrer" className="text-mint-700 underline">View photo</a>
                    ) : "—"}
                  </td>
                </tr>
              ))}
              {!hazards.length && (
                <tr><td colSpan={5} className="text-center py-6 text-slate-500">No hazards recorded for this site.</td></tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
