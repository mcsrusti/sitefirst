import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiUpload, formatBytes, formatDuration } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, ProgressBar, statusTone } from "../components/ui";

export default function Footage() {
  const { siteId, videos, videoId, setVideoId, refreshVideos, toast } = useApp();
  const [file, setFile] = useState(null);
  const [source, setSource] = useState("");
  const [captureDate, setCaptureDate] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [job, setJob] = useState(null);
  const navigate = useNavigate();
  const selected = videos.find((video) => video.id === videoId) || null;

  useEffect(() => {
    if (!selected?.id) {
      setJob(null);
      return;
    }
    api(`/api/videos/${selected.id}`)
      .then((data) => {
        setJob(data.jobs?.[0] || null);
      })
      .catch(() => setJob(null));
  }, [selected?.id]);

  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return undefined;
    const timer = setInterval(async () => {
      try {
        const next = await api(`/api/jobs/${job.id}`);
        setJob(next);
        if (!["queued", "running"].includes(next.status)) {
          await refreshVideos();
          toast(
            next.status === "completed" ? "Analysis finished." : next.error || next.message,
            next.status === "completed" ? "success" : "error"
          );
        }
      } catch (error) {
        toast(error.message, "error");
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [job, refreshVideos, toast]);

  async function upload(event) {
    event.preventDefault();
    if (!file) return toast("Choose a video file.", "error");
    if (!siteId) return toast("Select a site first.", "error");
    const body = new FormData();
    body.append("file", file);
    body.append("site_id", String(siteId));
    if (source.trim()) body.append("source", source.trim());
    if (captureDate) body.append("capture_date", captureDate);
    setBusy(true);
    setUploadProgress(0);
    try {
      const video = await apiUpload("/api/videos", body, setUploadProgress);
      setFile(null);
      setSource("");
      setCaptureDate("");
      event.target.reset();
      await refreshVideos();
      setVideoId(video.id);
      toast("Video uploaded.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(false);
      setUploadProgress(0);
    }
  }

  async function remove(video) {
    if (!window.confirm(`Delete ${video.original_name}?`)) return;
    try {
      await api(`/api/videos/${video.id}`, { method: "DELETE" });
      await refreshVideos();
      toast("Video deleted.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function analyse(video) {
    try {
      const created = await api(`/api/videos/${video.id}/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      setJob(created);
      setVideoId(video.id);
      await refreshVideos();
      toast(created.status === "running" ? "Analysis already running." : "Analysis started.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function cancel() {
    if (!job) return;
    try {
      const next = await api(`/api/jobs/${job.id}/cancel`, { method: "POST" });
      setJob(next);
      await refreshVideos();
      toast("Analysis cancelled.", "info");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="Drone Footage"
        subtitle="Upload any supported drone video. The original file is stored unchanged and can be analysed independently."
      />
      <form className="card mb-4 space-y-3 p-4" onSubmit={upload}>
        <div className="grid gap-3 md:grid-cols-4 md:items-end">
          <div className="md:col-span-2">
            <label className="label">Video file (MP4, AVI, MOV, MKV, WebM, M4V, WMV, MPEG)</label>
            <input
              className="field"
              type="file"
              accept="video/*,.mkv,.avi,.mov,.m4v,.wmv,.mpeg,.mpg"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </div>
          <div>
            <label className="label">Footage source / drone (optional)</label>
            <input
              className="field"
              placeholder="e.g. DJI Mavic 3E"
              value={source}
              onChange={(e) => setSource(e.target.value)}
            />
          </div>
          <div>
            <label className="label">Capture date (optional)</label>
            <input className="field" type="date" value={captureDate} onChange={(e) => setCaptureDate(e.target.value)} />
          </div>
        </div>
        <div className="flex justify-end">
          <button className="btn-primary" disabled={busy} type="submit">
            {busy ? `Uploading (${uploadProgress}%)…` : "Upload Drone Video"}
          </button>
        </div>
        {busy && (
          <div>
            <ProgressBar value={uploadProgress} />
          </div>
        )}
      </form>

      {!videos.length ? (
        <EmptyState title="No footage yet" body="Upload a drone video for this site. Each file is processed independently." />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <div className="space-y-2">
            {videos.map((video) => (
              <button
                key={video.id}
                onClick={() => setVideoId(video.id)}
                className={`card block w-full p-3 text-left transition ${video.id === videoId ? "ring-2 ring-mint-500" : ""}`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="truncate font-medium">{video.original_name}</span>
                  <Badge tone={statusTone(video.status)}>{video.status}</Badge>
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {formatBytes(video.size_bytes)} · {formatDuration(video.duration_sec)} · {video.created_at}
                </div>
              </button>
            ))}
          </div>
          {selected && (
            <section className="card p-4">
              <video key={selected.id} className="aspect-video w-full rounded-xl bg-navy-950" controls src={`/api/videos/${selected.id}/file`} />
              <dl className="mt-4 grid grid-cols-2 gap-3 text-sm md:grid-cols-3">
                <div><dt className="label">Filename</dt><dd className="break-all">{selected.original_name}</dd></div>
                <div><dt className="label">Duration</dt><dd>{formatDuration(selected.duration_sec)}</dd></div>
                <div><dt className="label">Resolution</dt><dd>{selected.width} × {selected.height}</dd></div>
                <div><dt className="label">Frame rate</dt><dd>{selected.fps ? Number(selected.fps).toFixed(2) : "—"} fps</dd></div>
                <div><dt className="label">Size</dt><dd>{formatBytes(selected.size_bytes)}</dd></div>
                <div><dt className="label">Source / Drone</dt><dd>{selected.source || "Not specified"}</dd></div>
                <div><dt className="label">Capture date</dt><dd>{selected.capture_date || "Not specified"}</dd></div>
                <div><dt className="label">Upload date</dt><dd className="text-xs">{selected.created_at}</dd></div>
                <div><dt className="label">Upload status</dt><dd><Badge tone={statusTone(selected.status)}>{selected.status}</Badge></dd></div>
              </dl>
              <div className="mt-4 flex flex-wrap gap-2">
                <button
                  className="btn-primary"
                  disabled={job && job.video_id === selected.id && ["queued", "running"].includes(job.status)}
                  onClick={() => analyse(selected)}
                >
                  {job && job.video_id === selected.id && ["queued", "running"].includes(job.status) ? "Processing…" : "Analyse Video"}
                </button>
                {job && job.video_id === selected.id && ["queued", "running"].includes(job.status) && (
                  <button className="btn-ghost" onClick={cancel}>Cancel</button>
                )}
                <button className="btn-navy" onClick={() => { setVideoId(selected.id); navigate("/analysis"); }}>Open AI analysis</button>
                <button className="btn-danger" onClick={() => remove(selected)}>Delete video</button>
              </div>
              {job && job.video_id === selected.id && (
                <div className="mt-4 rounded-xl bg-slate-50 p-3 text-sm">
                  <div className="mb-2 flex justify-between font-medium">
                    <span>{job.message || job.status}</span>
                    <span>{Math.round(job.progress || 0)}%</span>
                  </div>
                  <ProgressBar value={job.progress} />
                  <div className="mt-2 grid grid-cols-2 gap-2 text-xs text-slate-600 md:grid-cols-4">
                    <span>Processed {job.frames_done || 0} / {job.frames_total || 0}</span>
                    <span>Remaining {job.frames_remaining ?? Math.max(0, (job.frames_total || 0) - (job.frames_done || 0))}</span>
                    <span>Detections {job.detection_count || 0}</span>
                    <span>Tracks {job.track_count || 0}</span>
                  </div>
                  {job.error && <p className="mt-2 text-rose-700">{job.error}</p>}
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}
