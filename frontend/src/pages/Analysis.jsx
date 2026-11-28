import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, apiJson, downloadBlob, formatStamp, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, ProgressBar, statusTone } from "../components/ui";
import VideoStage from "../components/VideoStage";

const DEFAULT_CLASSES = ["person", "bicycle", "car", "motorcycle", "bus", "truck"];

export default function Analysis() {
  const { videos, videoId, setVideoId, toast, refreshVideos } = useApp();
  const [searchParams] = useSearchParams();
  const [tracking, setTracking] = useState(null);
  const [job, setJob] = useState(null);
  const [availableClasses, setAvailableClasses] = useState(DEFAULT_CLASSES);
  const [confidence, setConfidence] = useState(0.35);
  const [stride, setStride] = useState(2);
  const [device, setDevice] = useState("auto");
  const [classes, setClasses] = useState(DEFAULT_CLASSES);
  const [trailSeconds, setTrailSeconds] = useState(0);
  const [showBoxes, setShowBoxes] = useState(true);
  const [showTrails, setShowTrails] = useState(true);
  const [showLabels, setShowLabels] = useState(true);
  const [rate, setRate] = useState(1);
  const [seekRequest, setSeekRequest] = useState(null);
  const [highlight, setHighlight] = useState(null);
  const [hazards, setHazards] = useState([]);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const appliedParamsRef = useRef("");
  const video = videos.find((item) => item.id === videoId);

  const seekToTime = useCallback((seconds) => {
    setSeekRequest({ time: Number(seconds) || 0, seq: Date.now() + Math.random() });
  }, []);

  useEffect(() => {
    Promise.all([
      api("/api/settings").catch(() => null),
      api("/api/system").catch(() => null),
    ]).then(([settingsData, systemData]) => {
      if (settingsData?.settings) {
        const s = settingsData.settings;
        if (s.confidence) setConfidence(Number(s.confidence));
        if (s.frame_stride) setStride(Number(s.frame_stride));
        if (s.device) setDevice(s.device);
        if (s.trail_seconds != null) setTrailSeconds(Number(s.trail_seconds) || 0);
        if (s.classes) {
          const parsed = s.classes.split(",").map((c) => c.trim()).filter(Boolean);
          if (parsed.length) setClasses(parsed);
        }
      }
      if (systemData?.class_names) {
        const modelClasses = Object.values(systemData.class_names);
        const preferred = modelClasses.filter((name) =>
          ["person", "bicycle", "car", "motorcycle", "bus", "truck", "excavator", "bulldozer", "crane", "forklift", "dump_truck", "loader", "machinery"].includes(
            name.toLowerCase()
          )
        );
        const merged = preferred.length ? preferred : modelClasses.slice(0, 20);
        if (merged.length) setAvailableClasses(merged);
      }
    });
  }, []);

  useEffect(() => {
    const qVideo = Number(searchParams.get("video"));
    if (qVideo && qVideo !== videoId && videos.some((v) => v.id === qVideo)) {
      setVideoId(qVideo);
    }
  }, [searchParams, videos, videoId, setVideoId]);

  const loadTracking = useCallback(
    async (id) => {
      try {
        const data = await api(`/api/videos/${id}/tracking`);
        setTracking(data);
      } catch (error) {
        setTracking(null);
        if (error.status !== 404) toast(error.message, "error");
      }
    },
    [toast]
  );

  const loadHazards = useCallback(async (id) => {
    try {
      const data = await api(`/api/hazards?video_id=${id}`);
      setHazards(data.hazards);
    } catch {
      setHazards([]);
    }
  }, []);

  useEffect(() => {
    if (!videoId) {
      setTracking(null);
      setJob(null);
      setHazards([]);
      return;
    }
    setJob(null);
    setHighlight(null);
    loadTracking(videoId);
    loadHazards(videoId);
    api(`/api/videos/${videoId}`)
      .then((data) => {
        const latest = data.jobs?.[0] || null;
        setJob(latest);
      })
      .catch(() => setJob(null));
  }, [videoId, loadTracking, loadHazards]);

  useEffect(() => {
    const key = searchParams.toString();
    if (!key || appliedParamsRef.current === key) return;
    const t = searchParams.get("t");
    const track = searchParams.get("track");
    if (t != null) {
      seekToTime(Number(t));
    }
    if (track != null && track !== "") {
      setHighlight(Number(track));
    }
    appliedParamsRef.current = key;
  }, [searchParams, seekToTime, tracking]);

  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return undefined;
    const timer = setInterval(async () => {
      try {
        const next = await api(`/api/jobs/${job.id}`);
        setJob(next);
        if (next.status === "completed") {
          await Promise.all([loadTracking(next.video_id), loadHazards(next.video_id), refreshVideos()]);
          toast("Analysis complete.", "success");
        } else if (["failed", "cancelled"].includes(next.status)) {
          await refreshVideos();
          toast(next.error || next.message, "error");
        }
      } catch (error) {
        toast(error.message, "error");
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [job, loadTracking, loadHazards, refreshVideos, toast]);

  async function analyse() {
    if (!videoId) return;
    try {
      const created = await api(`/api/videos/${videoId}/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confidence, frame_stride: Number(stride), device, classes }),
      });
      setJob(created);
      await refreshVideos();
      toast("Analysis queued. Progress follows the processing job.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function cancel() {
    if (!job) return;
    const next = await api(`/api/jobs/${job.id}/cancel`, { method: "POST" });
    setJob(next);
    await refreshVideos();
  }

  async function review(hazard, status) {
    const updated = await apiJson(`/api/hazards/${hazard.id}`, "PUT", { status });
    setHazards((current) => current.map((item) => (item.id === updated.id ? updated : item)));
  }

  async function handleDownload(path, fallback) {
    try {
      await downloadBlob(path, fallback);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  const events = useMemo(
    () =>
      [
        ...(tracking?.events || []).map((event, index) => ({ ...event, key: `t-${index}` })),
        ...hazards.map((hazard) => ({ ...hazard, key: `h-${hazard.id}`, event_type: hazard.event_type })),
      ].sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0)),
    [tracking, hazards]
  );

  const totalDuration = duration || video?.duration_sec || 0;
  const hasCompleted = Boolean(tracking);

  return (
    <div>
      <PageHeader
        title="AI Video Analysis"
        subtitle="Bounding boxes, tracking IDs and trails are drawn from stored YOLO + ByteTrack results and follow the current playback time."
        actions={
          <select className="field max-w-xs" value={videoId || ""} onChange={(e) => setVideoId(Number(e.target.value))}>
            <option value="">Select footage</option>
            {videos.map((item) => (
              <option key={item.id} value={item.id}>
                {item.original_name}
              </option>
            ))}
          </select>
        }
      />
      {!video ? (
        <EmptyState title="Select a video" body="Upload drone footage first, then analyse it here." />
      ) : (
        <>
          <section className="card mb-4 grid gap-3 p-4 md:grid-cols-5">
            <label className="text-sm">
              Confidence {confidence}
              <input
                className="w-full"
                type="range"
                min="0.05"
                max="0.9"
                step="0.05"
                value={confidence}
                onChange={(e) => setConfidence(Number(e.target.value))}
              />
            </label>
            <label className="text-sm">
              Frame stride
              <input className="field" type="number" min="1" max="30" value={stride} onChange={(e) => setStride(e.target.value)} />
            </label>
            <label className="text-sm">
              Device
              <select className="field" value={device} onChange={(e) => setDevice(e.target.value)}>
                <option value="auto">Auto</option>
                <option value="cpu">CPU</option>
                <option value="cuda:0">GPU (cuda:0)</option>
              </select>
            </label>
            <div className="text-sm md:col-span-2">
              <div className="label">Classes</div>
              <div className="flex flex-wrap gap-2">
                {availableClasses.map((name) => (
                  <label key={name} className="flex items-center gap-1 text-xs">
                    <input
                      type="checkbox"
                      checked={classes.includes(name)}
                      onChange={(e) =>
                        setClasses((current) => (e.target.checked ? [...current, name] : current.filter((item) => item !== name)))
                      }
                    />
                    {name}
                  </label>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 md:col-span-5">
              <button
                className="btn-primary"
                disabled={job && ["queued", "running"].includes(job.status)}
                onClick={analyse}
              >
                {job && ["queued", "running"].includes(job.status) ? "Analysing…" : hasCompleted ? "Re-analyse Video" : "Analyse Video"}
              </button>
              {job && ["queued", "running"].includes(job.status) && (
                <button className="btn-ghost" onClick={cancel}>
                  Cancel
                </button>
              )}
              <button
                type="button"
                className="btn-ghost"
                disabled={!hasCompleted}
                onClick={() => handleDownload(`/api/videos/${video.id}/annotated?download=1`, `sitefirst-annotated-${video.id}.mp4`)}
              >
                Download annotated video
              </button>
              <button
                type="button"
                className="btn-ghost"
                disabled={!hasCompleted}
                onClick={() => handleDownload(`/api/reports/videos/${video.id}/detections.csv`, `sitefirst-detections-${video.id}.csv`)}
              >
                Export detections CSV
              </button>
              <button
                type="button"
                className="btn-ghost"
                disabled={!hasCompleted}
                onClick={() => handleDownload(`/api/videos/${video.id}/tracking?download=1`, `sitefirst-tracking-${video.id}.json`)}
              >
                Export tracking JSON
              </button>
              <label className="flex items-center gap-1 text-sm">
                <input type="checkbox" checked={showBoxes} onChange={(e) => setShowBoxes(e.target.checked)} /> Boxes
              </label>
              <label className="flex items-center gap-1 text-sm">
                <input type="checkbox" checked={showTrails} onChange={(e) => setShowTrails(e.target.checked)} /> Trails
              </label>
              <label className="flex items-center gap-1 text-sm">
                <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} /> Labels
              </label>
              <label className="flex items-center gap-2 text-sm">
                Speed
                <select className="field w-20" value={rate} onChange={(e) => setRate(Number(e.target.value))}>
                  {[0.5, 1, 1.5, 2].map((value) => (
                    <option key={value} value={value}>
                      {value}×
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {job && (
              <div className="md:col-span-5">
                <div className="mb-1 flex justify-between text-sm">
                  <span>
                    {job.message} · <Badge tone={statusTone(job.status)}>{job.status}</Badge>
                  </span>
                  <span>{Math.round(job.progress || 0)}%</span>
                </div>
                <ProgressBar value={job.progress} />
                <div className="mt-2 text-xs text-slate-600">
                  Frames processed {job.frames_done || 0} / {job.frames_total || 0} · Remaining{" "}
                  {job.frames_remaining ?? Math.max(0, (job.frames_total || 0) - (job.frames_done || 0))} · Detections{" "}
                  {job.detection_count || 0} · Tracks {job.track_count || 0}
                </div>
                {job.error && <p className="mt-2 text-sm text-rose-700">{job.error}</p>}
              </div>
            )}
          </section>

          <div className="grid gap-4 xl:grid-cols-[1.4fr_0.8fr]">
            <div>
              <VideoStage
                src={`/api/videos/${video.id}/file`}
                tracking={tracking}
                showBoxes={showBoxes}
                showTrails={showTrails}
                showLabels={showLabels}
                highlightId={highlight}
                trailSeconds={trailSeconds}
                playbackRate={rate}
                seekRequest={seekRequest}
                onTime={setTime}
                onDuration={setDuration}
              />
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <span>
                  Playback time {formatStamp(time)} / {formatStamp(totalDuration)}. Click any marker or event row to seek.
                </span>
                {highlight != null && (
                  <button type="button" className="btn-ghost py-1 text-xs" onClick={() => setHighlight(null)}>
                    Showing Track #{highlight} — Show all tracks
                  </button>
                )}
              </div>
              {tracking?.coordinate_note && <p className="mt-1 text-xs text-slate-500">{tracking.coordinate_note}</p>}
            </div>
            <div className="space-y-4">
              <section className="card p-4">
                <h2 className="font-semibold">Detection summary</h2>
                <div className="mt-2 flex flex-wrap gap-2">
                  {Object.entries(tracking?.summary || {}).map(([name, count]) => (
                    <Badge key={name} tone="navy">
                      {name}: {count}
                    </Badge>
                  ))}
                  {!tracking && <p className="text-sm text-slate-500">No completed analysis for this video yet.</p>}
                </div>
                {job?.preview_path && job?.status === "completed" && (
                  <img className="mt-3 max-h-48 w-full rounded-xl object-cover" alt="Evidence frame" src={`/api/jobs/${job.id}/preview`} />
                )}
              </section>
              <section className="card max-h-72 overflow-auto p-4">
                <div className="mb-2 flex items-center justify-between">
                  <h2 className="font-semibold">Object tracking</h2>
                  {highlight != null && (
                    <button type="button" className="text-xs font-semibold text-mint-500" onClick={() => setHighlight(null)}>
                      Clear highlight
                    </button>
                  )}
                </div>
                <table className="data">
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Class</th>
                      <th>Conf.</th>
                      <th>Span</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(tracking?.tracks || []).map((track) => (
                      <tr
                        key={track.track_id}
                        onClick={() => {
                          setHighlight((current) => (current === track.track_id ? null : track.track_id));
                          seekToTime(track.first_timestamp);
                        }}
                        className={`cursor-pointer ${highlight === track.track_id ? "bg-mint-100" : ""}`}
                      >
                        <td>#{track.track_id}</td>
                        <td>{track.class_name}</td>
                        <td>{track.avg_confidence}</td>
                        <td>
                          {formatStamp(track.first_timestamp)} – {formatStamp(track.last_timestamp)}
                        </td>
                      </tr>
                    ))}
                    {!(tracking?.tracks || []).length && (
                      <tr>
                        <td colSpan={4} className="text-slate-500">
                          No tracked objects recorded.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </section>
            </div>
          </div>

          <section className="card mt-4 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">Video timeline &amp; detection events</h2>
              <div className="flex flex-wrap gap-3 text-xs text-slate-600">
                <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-rose-600" /> Proximity / Zone alert</span>
                <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-mint-500" /> Track entry</span>
                <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-slate-400" /> Track exit</span>
              </div>
            </div>
            {totalDuration > 0 && (
              <div
                className="relative my-3 h-7 cursor-pointer rounded-xl bg-slate-100 px-1"
                onClick={(e) => {
                  const rect = e.currentTarget.getBoundingClientRect();
                  const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
                  seekToTime(ratio * totalDuration);
                }}
              >
                <div
                  className="absolute top-0 bottom-0 w-0.5 bg-navy-900"
                  style={{ left: `${Math.min(100, Math.max(0, (time / totalDuration) * 100))}%` }}
                />
                {events.map((event) => {
                  const pct = Math.min(99, Math.max(1, ((event.timestamp || 0) / totalDuration) * 100));
                  const isAlert = event.event_type === "potential_proximity" || String(event.event_type).startsWith("zone_");
                  const isEntry = event.event_type === "track_entry";
                  return (
                    <button
                      key={event.key}
                      type="button"
                      title={`${titleCase(event.event_type)} · Track #${event.track_id ?? "-"} @ ${formatStamp(event.timestamp)}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (event.track_id != null) setHighlight(event.track_id);
                        seekToTime(event.timestamp || 0);
                      }}
                      style={{ left: `${pct}%` }}
                      className={`absolute top-1.5 h-4 w-2 -translate-x-1/2 rounded-full transition hover:scale-125 ${
                        isAlert ? "bg-rose-600" : isEntry ? "bg-mint-500" : "bg-slate-400"
                      }`}
                    />
                  );
                })}
              </div>
            )}
            <p className="mb-3 text-xs text-slate-500">
              Potential proximity is a review flag, not an automatic danger finding. The COCO model does not reliably identify excavators or other plant.
            </p>
            <div className="table-wrap max-h-80 overflow-auto">
              <table className="data">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Type</th>
                    <th>Track</th>
                    <th>Status</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((event) => (
                    <tr key={event.key}>
                      <td>{formatStamp(event.timestamp)}</td>
                      <td>{titleCase(event.event_type)}</td>
                      <td>
                        #{event.track_id} {event.class_name || ""}
                      </td>
                      <td>{event.status ? <Badge tone={statusTone(event.status)}>{event.status}</Badge> : "—"}</td>
                      <td className="space-x-2">
                        <button
                          className="btn-ghost"
                          onClick={() => {
                            if (event.track_id != null) setHighlight(event.track_id);
                            seekToTime(event.timestamp || 0);
                          }}
                        >
                          View evidence
                        </button>
                        {event.id && event.status === "open" && (
                          <>
                            <button className="btn-ghost" onClick={() => review(event, "confirmed")}>
                              Confirm
                            </button>
                            <button className="btn-ghost" onClick={() => review(event, "dismissed")}>
                              Dismiss
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                  {!events.length && (
                    <tr>
                      <td colSpan={5} className="text-slate-500">
                        No timeline events recorded yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
