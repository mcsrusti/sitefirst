import { useEffect, useState } from "react";
import { Download, RefreshCw, Search, Users } from "lucide-react";
import { Badge, PageHeader, Spinner, Stat, statusTone } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api, downloadBlob, formatStamp, titleCase } from "../services/api";

export default function LiveAttendance() {
  const { sites, activeSiteId } = useAppState();
  const [siteFilter, setSiteFilter] = useState(activeSiteId ? String(activeSiteId) : "");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFilter, setDateFilter] = useState("");
  const [q, setQ] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    setErr("");
    try {
      const qs = new URLSearchParams();
      if (siteFilter) qs.set("site_id", siteFilter);
      if (statusFilter) qs.set("status", statusFilter);
      if (dateFilter) qs.set("date", dateFilter);
      if (q.trim()) qs.set("q", q.trim());
      const res = await api(`/api/attendance?${qs.toString()}`);
      setData(res);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const t = setInterval(() => load(true), 15000);
    return () => clearInterval(t);
  }, [siteFilter, statusFilter, dateFilter]);

  const exportQs = () => {
    const qs = new URLSearchParams();
    if (siteFilter) qs.set("site_id", siteFilter);
    if (statusFilter) qs.set("status", statusFilter);
    if (dateFilter) qs.set("date", dateFilter);
    return qs.toString();
  };

  return (
    <div>
      <PageHeader
        title="Who's Inside the Site? — Live Attendance"
        subtitle="Real-time site occupancy, entry/exit timestamps, and rejected access alerts (auto-refreshes every 15s)."
        actions={
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-ghost" onClick={() => load()}>
              <RefreshCw className="w-4 h-4" /> Refresh
            </button>
            <button type="button" className="btn-ghost" onClick={() => downloadBlob(`/api/reports/attendance/csv?${exportQs()}`, "attendance.csv")}>
              <Download className="w-4 h-4" /> CSV
            </button>
            <button type="button" className="btn-navy" onClick={() => downloadBlob(`/api/reports/attendance/pdf?${exportQs()}`, "attendance.pdf")}>
              <Download className="w-4 h-4" /> PDF
            </button>
          </div>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-5">
        <Stat label="Workers Inside Now" value={data?.summary?.workers_inside ?? 0} hint="Currently on site" />
        <Stat label="Entries Today" value={data?.summary?.entries_today ?? 0} hint="Verified entries" />
        <Stat label="Exits Today" value={data?.summary?.exits_today ?? 0} hint="Completed exits" />
        <Stat label="Rejected Scans Today" value={data?.summary?.rejected_today ?? 0} hint="Blocked attempts" />
      </div>

      <div className="card p-4 mb-5 flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            className="field pl-9"
            placeholder="Search worker name or email..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && load()}
          />
        </div>
        <select className="field w-48" value={siteFilter} onChange={(e) => setSiteFilter(e.target.value)}>
          <option value="">All authorized sites</option>
          {sites.map((s) => (
            <option key={s.id} value={s.id}>{s.name}</option>
          ))}
        </select>
        <select className="field w-40" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All statuses</option>
          <option value="inside">Inside</option>
          <option value="exited">Exited</option>
          <option value="rejected">Rejected</option>
        </select>
        <input type="date" className="field w-40" value={dateFilter} onChange={(e) => setDateFilter(e.target.value)} />
        <button type="button" className="btn-navy" onClick={() => load()}>Search</button>
      </div>

      {loading ? (
        <div className="p-8 flex justify-center"><Spinner /></div>
      ) : (
        <div className="space-y-5">
          <div className="card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 font-semibold text-slate-900 flex items-center gap-2">
              <Users className="w-4 h-4 text-mint-700" /> Currently Inside ({data?.inside?.length || 0})
            </div>
            <div className="overflow-x-auto">
              <table className="data">
                <thead>
                  <tr>
                    <th>Worker</th>
                    <th>Phone</th>
                    <th>Site</th>
                    <th>Entry Time</th>
                    <th>Method</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.inside || []).map((r) => (
                    <tr key={r.id}>
                      <td className="font-medium text-slate-900">{r.worker_name} <span className="text-xs text-slate-400">({r.worker_email})</span></td>
                      <td>{r.worker_phone || "—"}</td>
                      <td>{r.site_name}</td>
                      <td>{formatStamp(r.entry_time)}</td>
                      <td><Badge tone="green">{titleCase(r.entry_method)}</Badge></td>
                    </tr>
                  ))}
                  {!(data?.inside || []).length && (
                    <tr><td colSpan={5} className="text-center py-6 text-slate-500">No workers are currently inside the selected site(s).</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 font-semibold text-slate-900">Complete Entry & Exit Log</div>
            <div className="overflow-x-auto">
              <table className="data">
                <thead>
                  <tr>
                    <th>Worker</th>
                    <th>Site</th>
                    <th>Status</th>
                    <th>Entry Time</th>
                    <th>Exit Time</th>
                    <th>Reason / Note</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.logs || []).map((l) => (
                    <tr key={l.id}>
                      <td className="font-medium text-slate-900">{l.worker_name}</td>
                      <td>{l.site_name}</td>
                      <td><Badge tone={statusTone(l.status)}>{titleCase(l.status)}</Badge></td>
                      <td className="text-xs">{formatStamp(l.entry_time || l.created_at)}</td>
                      <td className="text-xs">{l.exit_time ? formatStamp(l.exit_time) : "—"}</td>
                      <td className="text-xs text-rose-700">{l.rejection_reason || "—"}</td>
                    </tr>
                  ))}
                  {!(data?.logs || []).length && (
                    <tr><td colSpan={6} className="text-center py-6 text-slate-500">No attendance logs matched the filters.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
