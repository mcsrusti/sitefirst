import { useEffect, useState } from "react";
import { api, downloadBlob, formatStamp, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";

export default function Reports() {
  const { siteId, videos, toast } = useApp();
  const [inspections, setInspections] = useState([]);
  const [handover, setHandover] = useState(null);

  useEffect(() => {
    if (!siteId) return;
    api(`/api/inspections?site_id=${siteId}`)
      .then((data) => setInspections(data.inspections))
      .catch((error) => toast(error.message, "error"));
  }, [siteId, toast]);

  async function handleDownload(path, fallback) {
    try {
      await downloadBlob(path, fallback);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function loadHandover(inspectionId) {
    try {
      setHandover(await api(`/api/reports/inspections/${inspectionId}/handover`));
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="Reports, Briefings & Shift Handover"
        subtitle="Generate pre-job crew briefings, shift handovers, PDF reports, and full JSON exports with evidence references."
      />
      <section className="card mb-4 p-4">
        <h2 className="font-semibold">Inspection PDFs, Shift Handovers &amp; Exports</h2>
        {!inspections.length ? (
          <p className="mt-2 text-sm text-slate-500">Create an inspection before generating a report.</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {inspections.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 px-3 py-2">
                <div>
                  <span className="font-medium">{item.name}</span>{" "}
                  <Badge tone={statusTone(item.status)}>{titleCase(item.status)}</Badge>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button className="btn-ghost" onClick={() => loadHandover(item.id)}>
                    Preview briefing &amp; handover
                  </button>
                  <button
                    className="btn-navy"
                    onClick={() => handleDownload(`/api/reports/inspections/${item.id}/handover.pdf`, `sitefirst-handover-${item.id}.pdf`)}
                  >
                    Handover PDF
                  </button>
                  <button
                    className="btn-primary"
                    onClick={() => handleDownload(`/api/reports/inspections/${item.id}/pdf`, `sitefirst-inspection-${item.id}.pdf`)}
                  >
                    Inspection PDF
                  </button>
                  <button
                    className="btn-ghost"
                    onClick={() => handleDownload(`/api/reports/inspections/${item.id}/export.json`, `sitefirst-inspection-${item.id}-export.json`)}
                  >
                    Export JSON
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {handover && (
        <section className="card mb-4 space-y-4 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <div>
              <h2 className="text-lg font-bold text-navy-900">Pre-Job Briefing &amp; Shift Handover — {handover.inspection?.name}</h2>
              <p className="text-xs text-slate-500">
                Site: {handover.site?.name} · Work area: {handover.work_area || "—"} · Latest decision:{" "}
                {titleCase(handover.latest_decision?.decision || "pending")} ({handover.latest_decision?.supervisor_name || "—"})
              </p>
            </div>
            <button className="btn-ghost" onClick={() => setHandover(null)}>
              Close preview
            </button>
          </div>

          <div className="grid gap-3 text-sm md:grid-cols-3">
            <div className="rounded-xl bg-slate-50 p-3">
              <div className="label">Work area &amp; route</div>
              <div>Work area: {handover.work_area || "—"}</div>
              <div>Entrance: {handover.selected_entrance || "Not assigned"}</div>
              <div>Destination: {handover.destination || "—"}</div>
              <div>Selected route: {handover.selected_route || "Not selected"}</div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3">
              <div className="label">Footage &amp; map version</div>
              <div>Video: {handover.video?.original_name || "None"}</div>
              <div>Source: {handover.video?.source || "—"}</div>
              <div>Captured: {handover.video?.capture_date || "—"}</div>
              <div>Map version: {handover.map_version || "—"}</div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3">
              <div className="label">Status counts</div>
              <div>Open hazards: {handover.open_hazards?.length || 0}</div>
              <div>Open corrective actions: {handover.open_actions?.length || 0}</div>
              <div>Pending ground checks: {handover.pending_ground_checks?.length || 0}</div>
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-3 text-sm">
            <div>
              <h3 className="mb-1 font-semibold">Known open hazards</h3>
              <ul className="space-y-1 text-xs">
                {(handover.open_hazards || []).map((h) => (
                  <li key={h.id} className="rounded-lg bg-rose-50 px-2 py-1 text-rose-900">
                    {titleCase(h.event_type)} · Track #{h.track_id ?? "—"} @ {formatStamp(h.timestamp)}
                  </li>
                ))}
                {!handover.open_hazards?.length && <li className="text-slate-500">No open hazards.</li>}
              </ul>
            </div>
            <div>
              <h3 className="mb-1 font-semibold">Action owners (open)</h3>
              <ul className="space-y-1 text-xs">
                {(handover.open_actions || []).map((a) => (
                  <li key={a.id} className="rounded-lg bg-slate-50 px-2 py-1">
                    {a.description} — <strong>{a.assignee || "Unassigned"}</strong>
                  </li>
                ))}
                {!handover.open_actions?.length && <li className="text-slate-500">No open actions.</li>}
              </ul>
            </div>
            <div>
              <h3 className="mb-1 font-semibold">Checks still to complete</h3>
              <ul className="space-y-1 text-xs">
                {(handover.pending_ground_checks || []).map((c) => (
                  <li key={c.id} className="rounded-lg bg-amber-50 px-2 py-1 text-amber-900">
                    {c.description} ({c.assignee || "Unassigned"})
                  </li>
                ))}
                {!handover.pending_ground_checks?.length && <li className="text-slate-500">All checks completed.</li>}
              </ul>
            </div>
          </div>

          {handover.evidence_references?.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-semibold">Evidence references</h3>
              <ul className="space-y-1 text-xs">
                {handover.evidence_references.map((ref, idx) => (
                  <li key={idx} className="flex items-center justify-between rounded-lg bg-slate-50 px-2 py-1">
                    <span>{titleCase(ref.kind)}: {ref.label}</span>
                    <a className="text-mint-500 hover:underline" href={ref.url} target="_blank" rel="noreferrer">Open reference</a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {!videos.length ? (
        <EmptyState title="No detection exports" body="Analyse a video to export its detections and tracks as CSV or JSON." />
      ) : (
        <section className="card p-4">
          <h2 className="font-semibold">Detection and tracking exports</h2>
          <ul className="mt-3 space-y-2">
            {videos.map((video) => {
              const ready = video.status === "analysed";
              return (
                <li key={video.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2">
                  <span className="text-sm font-medium">
                    {video.original_name}{" "}
                    {!ready && <span className="text-xs font-normal text-slate-500">({video.status} — analyse first)</span>}
                  </span>
                  <span className="flex gap-2">
                    <button
                      className="btn-ghost"
                      disabled={!ready}
                      onClick={() => handleDownload(`/api/reports/videos/${video.id}/detections.csv`, `sitefirst-detections-${video.id}.csv`)}
                    >
                      Detections CSV
                    </button>
                    <button
                      className="btn-ghost"
                      disabled={!ready}
                      onClick={() => handleDownload(`/api/reports/videos/${video.id}/tracks.csv`, `sitefirst-tracks-${video.id}.csv`)}
                    >
                      Tracks CSV
                    </button>
                    <button
                      className="btn-ghost"
                      disabled={!ready}
                      onClick={() => handleDownload(`/api/videos/${video.id}/tracking?download=1`, `sitefirst-tracking-${video.id}.json`)}
                    >
                      Tracking JSON
                    </button>
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
