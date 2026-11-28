import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, formatDuration } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, PageHeader, Stat, statusTone } from "../components/ui";

export default function Dashboard() {
  const { siteId, toast, setVideoId } = useApp();
  const [data, setData] = useState(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!siteId) return;
    api(`/api/dashboard?site_id=${siteId}`)
      .then(setData)
      .catch((error) => toast(error.message, "error"));
  }, [siteId, toast]);

  const stats = data?.stats || {};
  const actions = [
    ["Upload Drone Video", "/footage"],
    ["Start New Inspection", "/inspections"],
    ["Analyse Video", "/analysis"],
    ["Open Route Planner", "/routes"],
  ];

  return (
    <div>
      <PageHeader
        title="Dashboard"
        subtitle="Live counts from this site's stored footage, inspections, tracks and review items."
      />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Registered sites" value={stats.sites ?? "—"} hint="All sites when unfiltered at the API" />
        <Stat label="Uploaded videos" value={stats.videos ?? "—"} />
        <Stat label="Inspections" value={stats.inspections ?? "—"} />
        <Stat label="Vehicles detected" value={stats.vehicles ?? "—"} hint="Tracks on the latest completed job" />
        <Stat label="People detected" value={stats.people ?? "—"} />
        <Stat label="Potential hazards" value={stats.hazards ?? "—"} hint="Open items awaiting review" />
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
            <p className="text-sm text-slate-500">No tracked objects yet. Analyse a drone video to populate this chart.</p>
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
          <h2 className="mb-3 font-semibold">Recent video uploads</h2>
          <div className="space-y-2">
            {(data?.recent_videos || []).map((video) => (
              <button
                key={video.id}
                className="flex w-full items-center justify-between rounded-xl border border-slate-100 px-3 py-2 text-left hover:border-mint-500"
                onClick={() => {
                  setVideoId(video.id);
                  navigate("/footage");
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
            {!data?.recent_videos?.length && <p className="text-sm text-slate-500">No videos uploaded for this site.</p>}
          </div>
        </section>
        <section className="card p-4">
          <h2 className="mb-3 font-semibold">Recent inspection activity</h2>
          <div className="space-y-2">
            {(data?.recent_activity || []).map((item) => (
              <div key={item.id} className="rounded-xl bg-slate-50 px-3 py-2">
                <div className="text-sm font-medium">{item.message}</div>
                <div className="text-xs text-slate-500">{item.created_at}</div>
              </div>
            ))}
            {!data?.recent_activity?.length && <p className="text-sm text-slate-500">Activity will appear as you upload and review footage.</p>}
          </div>
          <h3 className="mb-2 mt-4 text-sm font-semibold">Safety status</h3>
          <div className="flex flex-wrap gap-2">
            {(data?.safety || []).map((row) => (
              <Badge key={row.status} tone={statusTone(row.status)}>
                {row.status}: {row.count}
              </Badge>
            ))}
            {(data?.inspection_status || []).map((row) => (
              <Badge key={row.status} tone={statusTone(row.status)}>
                inspections {row.status}: {row.count}
              </Badge>
            ))}
            {!data?.safety?.length && !data?.inspection_status?.length && (
              <p className="text-sm text-slate-500">No safety events recorded yet.</p>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
