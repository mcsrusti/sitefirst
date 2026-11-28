import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, formatStamp } from "../services/api";
import { useApp } from "../context/AppState";
import { EmptyState, PageHeader } from "../components/ui";

export default function Tracking() {
  const { videos, videoId, setVideoId, toast } = useApp();
  const [tracking, setTracking] = useState(null);
  const [selected, setSelected] = useState(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!videoId) return;
    api(`/api/videos/${videoId}/tracking`)
      .then((data) => {
        setTracking(data);
        setSelected(data.tracks?.[0]?.track_id || null);
      })
      .catch((error) => {
        setTracking(null);
        if (error.status !== 404) toast(error.message, "error");
      });
  }, [videoId, toast]);

  const track = tracking?.tracks?.find((item) => item.track_id === selected);

  return (
    <div>
      <PageHeader
        title="Object Tracking"
        subtitle="Each row is a ByteTrack identity stored for the selected video. IDs stay with an object while the tracker can follow it."
        actions={
          <select className="field" value={videoId || ""} onChange={(e) => setVideoId(Number(e.target.value))}>
            <option value="">Select footage</option>
            {videos.map((video) => <option key={video.id} value={video.id}>{video.original_name}</option>)}
          </select>
        }
      />
      {!tracking ? (
        <EmptyState title="No tracking data" body="Analyse a video first. Results are saved per video and are not mixed with other uploads." />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
          <div className="card table-wrap p-2">
            <table className="data">
              <thead>
                <tr><th>ID</th><th>Class</th><th>Confidence</th><th>First</th><th>Last</th><th>Points</th><th></th></tr>
              </thead>
              <tbody>
                {tracking.tracks.map((item) => (
                  <tr key={item.track_id} className={item.track_id === selected ? "bg-mint-100" : ""}>
                    <td>{item.class_name === "person" ? `Person ${item.track_id}` : `Vehicle ${item.track_id}`}</td>
                    <td>{item.class_name}</td>
                    <td>{item.avg_confidence}</td>
                    <td>{formatStamp(item.first_timestamp)}</td>
                    <td>{formatStamp(item.last_timestamp)}</td>
                    <td>{item.point_count}</td>
                    <td>
                      <button className="btn-ghost" onClick={() => setSelected(item.track_id)}>Path</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <aside className="card p-4">
            <h2 className="font-semibold">Selected trajectory</h2>
            {!track ? <p className="mt-2 text-sm text-slate-500">Select a track.</p> : (
              <>
                <p className="mt-2 text-sm">{track.class_name} · ID {track.track_id}</p>
                <p className="text-xs text-slate-500">{tracking.coordinate_note}</p>
                <svg viewBox={`0 0 ${tracking.width} ${tracking.height}`} className="mt-3 h-48 w-full rounded-xl bg-navy-950">
                  <polyline
                    fill="none"
                    stroke="#2AAB8B"
                    strokeWidth={Math.max(2, tracking.width / 200)}
                    points={track.points.map((p) => `${p.cx},${p.cy}`).join(" ")}
                  />
                </svg>
                <button
                  className="btn-primary mt-3"
                  onClick={() => navigate(`/analysis?video=${videoId}&t=${track.first_timestamp || 0}&track=${track.track_id}`)}
                >
                  Open in video
                </button>
                {tracking.repeated_vehicle_paths?.length > 0 && (
                  <p className="mt-3 text-xs text-slate-600">
                    Repeated vehicle paths (similar trajectories): {tracking.repeated_vehicle_paths.map((group) => group.join(", ")).join(" | ")}
                  </p>
                )}
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
