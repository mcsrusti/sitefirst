import { useEffect, useState } from "react";
import { ShieldCheck, RefreshCw, CheckCircle2, Camera } from "lucide-react";
import { Badge, Modal, PageHeader, Spinner, statusTone } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api, formatStamp, titleCase } from "../services/api";

export default function SafetyHazards() {
  const { sites, activeSiteId, setActiveSiteId } = useAppState();
  const [hazards, setHazards] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");
  const [editing, setEditing] = useState(null);
  const [photo, setPhoto] = useState(null);

  const load = async () => {
    setLoading(true);
    setErr("");
    try {
      const qs = new URLSearchParams();
      if (activeSiteId) qs.set("site_id", String(activeSiteId));
      const res = await api(`/api/hazards?${qs.toString()}`);
      setHazards(res.hazards || []);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [activeSiteId]);

  const handleSave = async (e) => {
    e.preventDefault();
    if (!editing) return;
    setErr("");
    setOk("");
    try {
      const fd = new FormData();
      fd.append("status", editing.status);
      fd.append("severity", editing.severity || "medium");
      fd.append("description", editing.description || "");
      fd.append("verification_notes", editing.verification_notes || "");
      if (photo) fd.append("evidence", photo);
      const res = await fetch(`/api/hazards/${editing.id}`, {
        method: "PUT",
        body: fd,
        credentials: "include",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "Failed to update hazard");
      setOk(`Hazard #${editing.id} updated to ${editing.status}.`);
      setEditing(null);
      setPhoto(null);
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const filtered = statusFilter ? hazards.filter((h) => h.status === statusFilter) : hazards;

  return (
    <div>
      <PageHeader
        title="Safety Hazard Verification"
        subtitle="Verify AI-detected and worker-reported hazards, attach verification photos, and mark hazards resolved."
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
          </div>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}
      {ok && <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800">{ok}</div>}

      <div className="card p-4 mb-4 flex flex-wrap gap-2 items-center">
        {["", "pending", "open", "verified", "resolved"].map((s) => (
          <button
            key={s || "all"}
            type="button"
            onClick={() => setStatusFilter(s)}
            className={statusFilter === s ? "btn-navy py-1.5 px-3 text-xs" : "btn-ghost py-1.5 px-3 text-xs"}
          >
            {s ? titleCase(s) : "All"}
          </button>
        ))}
      </div>

      <div className="card overflow-hidden">
        {loading ? (
          <div className="p-8 flex justify-center"><Spinner /></div>
        ) : (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Hazard</th>
                  <th>Severity</th>
                  <th>Status</th>
                  <th>Source</th>
                  <th>Time</th>
                  <th>Photo</th>
                  <th className="text-right">Action</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((h) => (
                  <tr key={h.id}>
                    <td>
                      <div className="font-medium text-slate-900">{h.title}</div>
                      {h.description && <div className="text-xs text-slate-500">{h.description}</div>}
                      {h.verification_notes && <div className="text-xs text-emerald-700 mt-0.5">Safety note: {h.verification_notes}</div>}
                    </td>
                    <td><Badge tone={h.severity === "high" ? "rose" : "amber"}>{titleCase(h.severity)}</Badge></td>
                    <td><Badge tone={statusTone(h.status)}>{titleCase(h.status)}</Badge></td>
                    <td className="text-xs text-slate-500">{h.reported_by_name ? `Reported by ${h.reported_by_name}` : "AI / Inspection"}</td>
                    <td className="text-xs text-slate-500">{formatStamp(h.created_at)}</td>
                    <td className="text-xs">
                      {h.evidence_url ? (
                        <a href={h.evidence_url} target="_blank" rel="noreferrer" className="text-mint-700 underline">View</a>
                      ) : "—"}
                    </td>
                    <td className="text-right">
                      <button type="button" className="btn-navy py-1 px-2.5 text-xs" onClick={() => setEditing({ ...h })}>
                        <ShieldCheck className="w-3.5 h-3.5" /> Verify / Update
                      </button>
                    </td>
                  </tr>
                ))}
                {!filtered.length && (
                  <tr><td colSpan={7} className="text-center py-8 text-slate-500">No hazards matched this status filter.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {editing && (
        <Modal title={`Verify Hazard: ${editing.title}`} onClose={() => setEditing(null)}>
          <form onSubmit={handleSave} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="label">Status</label>
                <select className="field" value={editing.status} onChange={(e) => setEditing({ ...editing, status: e.target.value })}>
                  <option value="pending">Pending</option>
                  <option value="verified">Verified</option>
                  <option value="resolved">Resolved</option>
                  <option value="dismissed">Dismissed</option>
                </select>
              </div>
              <div>
                <label className="label">Severity</label>
                <select className="field" value={editing.severity || "medium"} onChange={(e) => setEditing({ ...editing, severity: e.target.value })}>
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">Hazard description</label>
              <textarea className="field" rows={2} value={editing.description || ""} onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
            </div>
            <div>
              <label className="label">Safety officer verification notes</label>
              <textarea className="field" rows={2} placeholder="Control measures taken or route warning..." value={editing.verification_notes || ""} onChange={(e) => setEditing({ ...editing, verification_notes: e.target.value })} />
            </div>
            <div>
              <label className="label flex items-center gap-1.5"><Camera className="w-3.5 h-3.5" /> Upload verification photo</label>
              <input type="file" accept="image/*" className="text-xs" onChange={(e) => setPhoto(e.target.files?.[0] || null)} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" className="btn-ghost" onClick={() => setEditing(null)}>Cancel</button>
              <button type="submit" className="btn-primary"><CheckCircle2 className="w-4 h-4" /> Save Hazard Status</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
