import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader } from "../components/ui";

export default function Timeline() {
  const { siteId, setVideoId, toast } = useApp();
  const [events, setEvents] = useState([]);
  const navigate = useNavigate();

  useEffect(() => {
    if (!siteId) return;
    api(`/api/timeline?site_id=${siteId}`)
      .then((data) => setEvents(data.events))
      .catch((error) => toast(error.message, "error"));
  }, [siteId, toast]);

  function openPrimary(event) {
    if (event.video_id) setVideoId(event.video_id);
    const p = event.payload || {};
    if (p.x != null && p.y != null) {
      navigate(`/map?x=${p.x}&y=${p.y}`);
    } else if (event.inspection_id) {
      navigate(`/inspections/${event.inspection_id}`);
    } else if (event.event_type?.includes("route")) {
      navigate("/routes");
    } else if (event.event_type?.includes("map") || event.event_type?.includes("zone") || event.event_type?.includes("pin") || event.event_type?.includes("survey")) {
      navigate("/map");
    } else if (event.video_id) {
      navigate(`/analysis?video=${event.video_id}${p.timestamp != null ? `&t=${p.timestamp}` : ""}`);
    }
  }

  return (
    <div>
      <PageHeader
        title="Activity Timeline"
        subtitle="Automatic log of footage uploads, completed analysis, findings, route tests, decisions, assignments, site changes and closures. Click an event to open its map location or evidence."
      />
      {!events.length ? (
        <EmptyState title="No activity" body="Actions you take in SITEFIRST are recorded here." />
      ) : (
        <ol className="relative space-y-3 border-l border-slate-200 pl-5">
          {events.map((event) => {
            const p = event.payload || {};
            const hasMap = p.x != null && p.y != null;
            const hasEvidence = p.photo_url || p.evidence_url;
            return (
              <li key={event.id}>
                <span className="absolute -left-1.5 mt-2 h-3 w-3 rounded-full bg-mint-500" />
                <div
                  className="card cursor-pointer p-3 transition hover:-translate-y-0.5"
                  onClick={() => openPrimary(event)}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Badge tone="navy">{titleCase(event.event_type)}</Badge>
                    <span className="text-xs text-slate-400">{event.created_at}</span>
                  </div>
                  <div className="mt-1.5 text-sm font-medium text-navy-900">{event.message}</div>
                  <div className="mt-2 flex flex-wrap gap-2 text-xs">
                    {hasMap && (
                      <button
                        type="button"
                        className="btn-ghost py-1 text-xs"
                        onClick={(e) => {
                          e.stopPropagation();
                          navigate(`/map?x=${p.x}&y=${p.y}`);
                        }}
                      >
                        Map location ({Number(p.x).toFixed(0)}, {Number(p.y).toFixed(0)})
                      </button>
                    )}
                    {event.video_id && (
                      <button
                        type="button"
                        className="btn-ghost py-1 text-xs"
                        onClick={(e) => {
                          e.stopPropagation();
                          setVideoId(event.video_id);
                          navigate(`/analysis?video=${event.video_id}${p.timestamp != null ? `&t=${p.timestamp}` : ""}`);
                        }}
                      >
                        Video evidence{p.timestamp != null ? ` (${Number(p.timestamp).toFixed(1)}s)` : ""}
                      </button>
                    )}
                    {event.inspection_id && (
                      <button
                        type="button"
                        className="btn-ghost py-1 text-xs"
                        onClick={(e) => {
                          e.stopPropagation();
                          navigate(`/inspections/${event.inspection_id}`);
                        }}
                      >
                        Open inspection
                      </button>
                    )}
                    {hasEvidence && (
                      <a
                        className="btn-ghost py-1 text-xs text-mint-500"
                        href={p.photo_url || p.evidence_url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                      >
                        View attachment
                      </a>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
