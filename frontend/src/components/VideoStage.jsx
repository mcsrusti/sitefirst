import { useEffect, useRef, useState } from "react";
import { Pause, Play, SkipBack, SkipForward } from "lucide-react";

const COLORS = {
  person: "#1F8A70",
  car: "#2563EB",
  truck: "#C2410C",
  bus: "#7C3AED",
  motorcycle: "#0F766E",
  bicycle: "#0E7490",
};

function colorForClass(name) {
  if (COLORS[name]) return COLORS[name];
  let hash = 0;
  for (let i = 0; i < String(name).length; i += 1) {
    hash = String(name).charCodeAt(i) + ((hash << 5) - hash);
  }
  const palette = ["#D97706", "#0284C7", "#9333EA", "#DB2777", "#059669"];
  return palette[Math.abs(hash) % palette.length];
}

function fit(cw, ch, vw, vh) {
  if (!vw || !vh) return { scale: 1, ox: 0, oy: 0 };
  const scale = Math.min(cw / vw, ch / vh);
  const dw = vw * scale;
  const dh = vh * scale;
  return { scale, ox: (cw - dw) / 2, oy: (ch - dh) / 2 };
}

function sampleAt(points, time) {
  if (!points?.length) return null;
  let lo = 0;
  let hi = points.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (points[mid].t <= time + 0.08) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  if (ans < 0) return null;
  if (time - points[ans].t > 1.25) return null;
  return ans;
}

export default function VideoStage({
  src,
  tracking,
  showBoxes = true,
  showTrails = true,
  showLabels = true,
  highlightId = null,
  trailSeconds = 0,
  playbackRate = 1,
  seekRequest = null,
  onTime,
  onDuration,
  videoRef: externalRef,
}) {
  const localRef = useRef(null);
  const videoRef = externalRef || localRef;
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const onTimeRef = useRef(onTime);
  onTimeRef.current = onTime;
  const onDurationRef = useRef(onDuration);
  onDurationRef.current = onDuration;
  const lastReported = useRef(-1);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const video = videoRef.current;
    if (video) video.playbackRate = playbackRate;
  }, [playbackRate, videoRef, src]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || seekRequest == null) return;
    const target = typeof seekRequest === "number" ? seekRequest : seekRequest.time;
    if (target == null || Number.isNaN(Number(target))) return;
    video.currentTime = Math.max(0, Number(target));
  }, [seekRequest, videoRef]);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!video || !canvas || !wrap) return undefined;
    let frame = 0;
    const draw = () => {
      const width = wrap.clientWidth;
      const height = wrap.clientHeight;
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, width, height);
      const vw = video.videoWidth || tracking?.width || 0;
      const vh = video.videoHeight || tracking?.height || 0;
      const { scale, ox, oy } = fit(width, height, vw, vh);
      const time = video.currentTime || 0;
      if (onTimeRef.current && Math.abs(time - lastReported.current) > 0.1) {
        lastReported.current = time;
        onTimeRef.current(time);
      }
      const tracks = tracking?.tracks || [];
      for (const track of tracks) {
        const index = sampleAt(track.points, time);
        if (index == null) continue;
        const isHighlighted = highlightId === track.track_id;
        if (highlightId != null && !isHighlighted) continue;
        const color = colorForClass(track.class_name);
        ctx.strokeStyle = color;
        ctx.fillStyle = color;
        ctx.lineWidth = isHighlighted ? 3 : 2;
        if (showTrails) {
          ctx.beginPath();
          let started = false;
          const minTime = trailSeconds > 0 && !isHighlighted ? time - trailSeconds : -Infinity;
          for (let i = 0; i <= index; i += 1) {
            const p = track.points[i];
            if (p.t < minTime) continue;
            const x = ox + p.cx * scale;
            const y = oy + p.cy * scale;
            if (!started) {
              ctx.moveTo(x, y);
              started = true;
            } else ctx.lineTo(x, y);
          }
          ctx.stroke();
        }
        if (showBoxes) {
          const p = track.points[index];
          const x = ox + p.x1 * scale;
          const y = oy + p.y1 * scale;
          const w = (p.x2 - p.x1) * scale;
          const h = (p.y2 - p.y1) * scale;
          ctx.strokeRect(x, y, w, h);
          if (showLabels) {
            const label = `${track.class_name} #${track.track_id} ${(p.conf || 0).toFixed(2)}`;
            ctx.font = "12px Source Sans 3, sans-serif";
            const tw = ctx.measureText(label).width + 8;
            ctx.fillStyle = color;
            ctx.fillRect(x, Math.max(0, y - 18), tw, 18);
            ctx.fillStyle = "#fff";
            ctx.fillText(label, x + 4, Math.max(12, y - 5));
          }
        }
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [tracking, showBoxes, showTrails, showLabels, highlightId, trailSeconds, videoRef]);

  function step(direction) {
    const video = videoRef.current;
    if (!video) return;
    const fps = tracking?.fps || 25;
    video.pause();
    const next = Math.min(video.duration || Infinity, Math.max(0, (video.currentTime || 0) + direction / fps));
    video.currentTime = next;
  }

  function togglePlay() {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) video.play().catch(() => {});
    else video.pause();
  }

  return (
    <div>
      <div ref={wrapRef} className="relative aspect-video w-full overflow-hidden rounded-2xl bg-navy-950">
        <video
          ref={videoRef}
          src={src}
          className="h-full w-full object-contain"
          controls
          playsInline
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => setPlaying(false)}
          onLoadedMetadata={(e) => {
            if (onDurationRef.current && Number.isFinite(e.currentTarget.duration)) {
              onDurationRef.current(e.currentTarget.duration);
            }
          }}
        />
        <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" />
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className="btn-navy" onClick={togglePlay}>
          {playing ? <Pause size={15} /> : <Play size={15} />}
          {playing ? "Pause" : "Play"}
        </button>
        <button type="button" className="btn-ghost" onClick={() => step(-1)}>
          <SkipBack size={15} />
          Previous frame
        </button>
        <button type="button" className="btn-ghost" onClick={() => step(1)}>
          <SkipForward size={15} />
          Next frame
        </button>
      </div>
    </div>
  );
}
