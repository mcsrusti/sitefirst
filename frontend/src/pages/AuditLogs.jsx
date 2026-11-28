import { useEffect, useState } from "react";
import { RefreshCw, QrCode, FileText } from "lucide-react";
import { Badge, PageHeader, Spinner, statusTone } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api, apiJson, formatStamp, titleCase } from "../services/api";

export default function AuditLogs() {
  const { sites } = useAppState();
  const [logs, setLogs] = useState([]);
  const [qrSessions, setQrSessions] = useState([]);
  const [siteFilter, setSiteFilter] = useState("");
  const [actionFilter, setActionFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState("logs");
  const [err, setErr] = useState("");

  const load = async () => {
    setLoading(true);
    setErr("");
    try {
      const qs = new URLSearchParams();
      if (siteFilter) qs.set("site_id", siteFilter);
      if (actionFilter.trim()) qs.set("action", actionFilter.trim());
      const [l, q] = await Promise.all([
        api(`/api/admin/audit-logs?${qs.toString()}`),
        api("/api/admin/qr-sessions"),
      ]);
      setLogs(l.logs || []);
      setQrSessions(q.sessions || []);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [siteFilter]);

  const revokeSession = async (id) => {
    try {
      await apiJson(`/api/qr/sessions/${id}/revoke`, "POST", {});
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="Audit Logs & QR Governance"
        subtitle="System-wide security events, access rejections, login activity, and active QR sessions."
        actions={
          <button type="button" className="btn-ghost" onClick={load}>
            <RefreshCw className="w-4 h-4" /> Refresh
          </button>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}

      <div className="flex items-center gap-2 mb-4">
        <button type="button" className={tab === "logs" ? "btn-navy" : "btn-ghost"} onClick={() => setTab("logs")}>
          <FileText className="w-4 h-4" /> Audit logs ({logs.length})
        </button>
        <button type="button" className={tab === "qr" ? "btn-navy" : "btn-ghost"} onClick={() => setTab("qr")}>
          <QrCode className="w-4 h-4" /> All QR sessions ({qrSessions.length})
        </button>
      </div>

      {tab === "logs" ? (
        <>
          <div className="card p-4 mb-4 flex flex-wrap gap-3 items-center">
            <select className="field w-56" value={siteFilter} onChange={(e) => setSiteFilter(e.target.value)}>
              <option value="">All sites</option>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
            <input
              className="field flex-1 min-w-[200px]"
              placeholder="Filter action (e.g. login_failed, qr_scan_rejected, user_created)"
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && load()}
            />
            <button type="button" className="btn-navy" onClick={load}>Apply</button>
          </div>
          <div className="card overflow-hidden">
            {loading ? (
              <div className="p-8 flex justify-center"><Spinner /></div>
            ) : (
              <div className="overflow-x-auto">
                <table className="data">
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>User</th>
                      <th>Action</th>
                      <th>Resource</th>
                      <th>Details</th>
                      <th>IP</th>
                    </tr>
                  </thead>
                  <tbody>
                    {logs.map((l) => (
                      <tr key={l.id}>
                        <td className="whitespace-nowrap text-xs text-slate-500">{formatStamp(l.created_at)}</td>
                        <td>{l.user_name ? `${l.user_name} (${l.user_email})` : l.user_email || "System"}</td>
                        <td><Badge tone={l.action.includes("fail") || l.action.includes("reject") ? "rose" : "slate"}>{l.action}</Badge></td>
                        <td className="text-xs text-slate-600">{l.resource_type} {l.resource_id ? `#${l.resource_id}` : ""}</td>
                        <td className="text-xs text-slate-700 max-w-md">{l.details}</td>
                        <td className="text-xs text-slate-400">{l.ip_address || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      ) : (
        <div className="card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Site</th>
                  <th>Type</th>
                  <th>Created by</th>
                  <th>Expires at</th>
                  <th>Status</th>
                  <th className="text-right">Action</th>
                </tr>
              </thead>
              <tbody>
                {qrSessions.map((q) => (
                  <tr key={q.id}>
                    <td className="font-medium text-slate-900">{q.site_name}</td>
                    <td><Badge tone={q.session_type === "entry" ? "green" : "navy"}>{titleCase(q.session_type)}</Badge></td>
                    <td>{q.created_by_name}</td>
                    <td className="text-xs text-slate-500">{formatStamp(q.expires_at)}</td>
                    <td><Badge tone={statusTone(q.effective_status || q.status)}>{titleCase(q.effective_status || q.status)}</Badge></td>
                    <td className="text-right">
                      {q.effective_status === "active" ? (
                        <button type="button" className="btn-danger py-1 px-2.5 text-xs" onClick={() => revokeSession(q.id)}>
                          Revoke
                        </button>
                      ) : (
                        <span className="text-xs text-slate-400">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
