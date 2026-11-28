import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { QrCode, ScanLine, ShieldAlert } from "lucide-react";
import { api, formatDuration, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, PageHeader, Stat, statusTone } from "../components/ui";

export default function Dashboard() {
  const { user, site, siteId, toast, setVideoId } = useApp();
  const [data, setData] = useState(null);
  const [adminStats, setAdminStats] = useState(null);
  const [workerAttendance, setWorkerAttendance] = useState(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!user) return;
    if (user.role === "admin") {
      api("/api/admin/stats").then(setAdminStats).catch(() => {});
    }
    if (user.role === "worker") {
      api("/api/attendance/me").then(setWorkerAttendance).catch(() => {});
    }
    if (!siteId) {
      setData(null);
      return;
    }
    api(`/api/dashboard?site_id=${siteId}`)
      .then(setData)
      .catch((error) => toast(error.message, "error"));
  }, [user, siteId, toast]);

  if (user?.role === "worker") {
    const inside = workerAttendance?.currently_inside?.[0] || null;
    const stats = data?.stats || {};
    return (
      <div>
        <PageHeader
          title={`Welcome, ${user.full_name}`}
          subtitle="Scan site entry/exit QR codes, view approved walking routes, and complete your assigned ground checks."
        />

        <div className="grid gap-4 md:grid-cols-2">
          <button
            onClick={() => navigate("/worker/scan?mode=entry")}
            className="card flex items-center justify-between bg-mint-500 p-6 text-left text-white transition hover:bg-mint-400"
          >
            <div>
              <div className="text-xs font-semibold uppercase tracking-wide text-white/80">Site Check-In</div>
              <div className="mt-1 text-2xl font-bold">SCAN QR TO ENTER</div>
              <div className="mt-1 text-xs text-white/90">Scan supervisor&apos;s entry QR with camera or code</div>
            </div>
            <ScanLine size={38} />
          </button>
          <button
            onClick={() => navigate("/worker/scan?mode=exit")}
            className="card flex items-center justify-between bg-navy-900 p-6 text-left text-white transition hover:bg-navy-800"
          >
            <div>
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-300">Site Check-Out</div>
              <div className="mt-1 text-2xl font-bold">SCAN QR TO EXIT</div>
              <div className="mt-1 text-xs text-slate-300">Record exit time when leaving the construction site</div>
            </div>
            <QrCode size={38} />
          </button>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <Stat
            label="Check-in status"
            value={inside ? "INSIDE SITE" : "NOT CHECKED IN"}
            hint={inside ? `${inside.site_name} since ${inside.entry_time}` : "Scan Entry QR upon arrival"}
          />
          <Stat label="Assigned sites" value={stats.sites ?? "—"} />
          <Stat label="My pending ground tasks" value={stats.pending_checks ?? "—"} />
        </div>

        {site && (
          <section className="card mt-4 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">Site status &amp; safety announcements — {site.name}</h2>
              <Badge tone={site.entry_status === "open" ? "green" : "rose"}>
                ENTRY {(site.entry_status || "open").toUpperCase()}
              </Badge>
            </div>
            {site.restriction_reason && (
              <p className="mt-2 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-800">
                <ShieldAlert className="mr-1 inline" size={15} /> {site.restriction_reason}
              </p>
            )}
            <p className="mt-2 text-sm text-slate-600">
              {site.safety_announcements || "No special announcements posted. Follow supervisor-approved walking routes."}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button className="btn-primary" onClick={() => navigate("/worker/routes")}>View approved routes</button>
              <button className="btn-ghost" onClick={() => navigate("/ground")}>My ground tasks</button>
              <button className="btn-ghost" onClick={() => navigate("/worker/report-hazard")}>Report hazard</button>
              <button className="btn-ghost" onClick={() => navigate("/worker/attendance")}>My attendance history</button>
            </div>
          </section>
        )}
      </div>
    );
  }

  const stats = data?.stats || {};
  const quickActionsByRole = {
    admin: [
      ["Manage Users & Roles", "/admin/users"],
      ["Sites & Team Access", "/team"],
      ["QR Entry Management", "/qr-management"],
      ["Audit Logs", "/audit-logs"],
    ],
    supervisor: [
      ["Upload Drone Video", "/footage"],
      ["Start New Inspection", "/inspections"],
      ["QR Entry Management", "/qr-management"],
      ["Live Attendance", "/attendance"],
    ],
    safety_officer: [
      ["Verify Hazards", "/hazards"],
      ["Review Route Safety", "/routes"],
      ["Ground Verification", "/ground"],
      ["Live Attendance", "/attendance"],
    ],
    project_manager: [
      ["View Inspections", "/inspections"],
      ["Live Site Attendance", "/attendance"],
      ["Export Reports", "/reports"],
      ["Activity Timeline", "/timeline"],
    ],
  };
  const actions = quickActionsByRole[user?.role] || quickActionsByRole.supervisor;

  return (
    <div>
      <PageHeader
        title={`${titleCase(user?.role || "Supervisor")} Dashboard`}
        subtitle="Live authorized metrics for your assigned sites, inspections, detections and site attendance."
      />

      {user?.role === "admin" && adminStats && (
        <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Total registered users" value={adminStats.total_users} hint={`${adminStats.active_users} active`} />
          <Stat label="Active QR sessions" value={adminStats.active_qr_sessions} />
          <Stat label="Workers inside (all sites)" value={adminStats.workers_inside} />
          <Stat label="Total open hazards" value={adminStats.open_hazards} />
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Authorized sites" value={stats.sites ?? "—"} />
        <Stat label="Uploaded videos" value={stats.videos ?? "—"} />
        <Stat label="Inspections" value={stats.inspections ?? "—"} />
        <Stat label="Vehicles detected" value={stats.vehicles ?? "—"} />
        <Stat label="People detected" value={stats.people ?? "—"} />
        <Stat label="Potential hazards" value={stats.hazards ?? "—"} hint="Open / pending / verified" />
        <Stat label="Pending ground checks" value={stats.pending_checks ?? "—"} />
        <Stat label="Completed inspections" value={stats.completed_inspections ?? "—"} hint="Status: reviewed" />
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {actions.map(([label, path]) => (
          <button key={label} className="btn-navy" onClick={() => navigate(path)}>
            {label}
          </button>
        ))}
      </div>

      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <section className="card p-4">
          <h2 className="mb-3 font-semibold">Vehicle and person classes</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data?.detections_by_class || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="class_name" />
                <YAxis allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="count" fill="#1F8A70" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          {!data?.detections_by_class?.length && (
            <p className="text-sm text-slate-500">No tracked objects yet for this site.</p>
          )}
        </section>
        <section className="card p-4">
          <h2 className="mb-3 font-semibold">Inspection history</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data?.inspections_by_day || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="date" />
                <YAxis allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="count" fill="#0B1F3A" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          {!data?.inspections_by_day?.length && (
            <p className="text-sm text-slate-500">No inspections created for this site yet.</p>
          )}
        </section>
        <section className="card p-4">
          <h2 className="mb-3 font-semibold">Recent authorized video uploads</h2>
          <div className="space-y-2">
            {(data?.recent_videos || []).map((video) => (
              <button
                key={video.id}
                className="flex w-full items-center justify-between rounded-xl border border-slate-100 px-3 py-2 text-left hover:border-mint-500"
                onClick={() => {
                  setVideoId(video.id);
                  navigate("/analysis");
                }}
              >
                <span>
                  <span className="block font-medium">{video.original_name}</span>
                  <span className="text-xs text-slate-500">
                    {formatDuration(video.duration_sec)} · {video.width}×{video.height}
                  </span>
                </span>
                <Badge tone={statusTone(video.status)}>{video.status}</Badge>
              </button>
            ))}
            {!data?.recent_videos?.length && <p className="text-sm text-slate-500">No authorized videos for this site.</p>}
          </div>
        </section>
        <section className="card p-4">
          <h2 className="mb-3 font-semibold">Recent activity &amp; safety status</h2>
          <div className="space-y-2">
            {(data?.recent_activity || []).map((item) => (
              <div key={item.id} className="rounded-xl bg-slate-50 px-3 py-2">
                <div className="text-sm font-medium">{item.message}</div>
                <div className="text-xs text-slate-500">{item.created_at}</div>
              </div>
            ))}
            {!data?.recent_activity?.length && <p className="text-sm text-slate-500">Activity appears here as authorized actions occur.</p>}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {(data?.safety || []).map((row) => (
              <Badge key={row.status} tone={statusTone(row.status)}>
                hazards {row.status}: {row.count}
              </Badge>
            ))}
            {(data?.inspection_status || []).map((row) => (
              <Badge key={row.status} tone={statusTone(row.status)}>
                inspections {row.status}: {row.count}
              </Badge>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
