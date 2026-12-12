import { useEffect, useRef, useState } from "react";

const ZONE_COLORS = {
  restricted: "rgba(190, 18, 60, 0.28)",
  excavation: "rgba(180, 83, 9, 0.28)",
  loading: "rgba(37, 99, 235, 0.22)",
  machinery: "rgba(124, 58, 237, 0.25)",
  blocked_entrance: "rgba(15, 23, 42, 0.35)",
  pedestrian_only: "rgba(31, 138, 112, 0.28)",
  warning: "rgba(234, 179, 8, 0.28)",
};

function applyHomography(matrix, x, y) {
  if (!matrix) return [x, y];
  const z = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2];
  if (!z) return [x, y];
  return [
    (matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]) / z,
    (matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]) / z,
  ];
}

export function mapPoint(siteMap, x, y, trackingWidth = 0, trackingHeight = 0) {
  if (!siteMap) return [x, y];
  if (siteMap.coordinate_mode === "video_pixels") return [x, y];
  if (siteMap.homography) return applyHomography(siteMap.homography, x, y);
  if (siteMap.width && siteMap.height && trackingWidth && trackingHeight) {
    return [(x * siteMap.width) / trackingWidth, (y * siteMap.height) / trackingHeight];
  }
  return [x, y];
}

export default function SiteCanvas({
  imageUrl,
  siteMap,
  zones = [],
  routes = [],
  tracks = [],
  trackDimensions = null,
  pins = [],
  markers = [],
  imageDetections = [],
  draft = [],
  tool = "pan",
  highlightTrack = null,
  highlightSegment = null,
  suggestedRoute = null,
  suggestedRoutes = [],
  showCorridor = false,
  onImageClick,
  onMarkerClick,
}) {
  const wrapRef = useRef(null);
  const canvasRef = useRef(null);
  const [view, setView] = useState({ x: 0, y: 0, scale: 1 });
  const drag = useRef(null);
  const [natural, setNatural] = useState({ w: siteMap?.width || 1, h: siteMap?.height || 1 });
  const [image, setImage] = useState(null);

  useEffect(() => {
    if (!imageUrl) {
      setImage(null);
      return;
    }
    const next = new Image();
    next.onload = () => {
      setNatural({ w: next.naturalWidth, h: next.naturalHeight });
      setImage(next);
      const wrap = wrapRef.current;
      if (wrap && next.naturalWidth && next.naturalHeight) {
        const fitScale = Math.min(
          1,
          (wrap.clientWidth - 20) / next.naturalWidth,
          ((wrap.clientHeight || 540) - 20) / next.naturalHeight
        );
        const s = Math.max(0.2, fitScale);
        setView({
          x: Math.max(0, (wrap.clientWidth - next.naturalWidth * s) / 2),
          y: Math.max(0, ((wrap.clientHeight || 540) - next.naturalHeight * s) / 2),
          scale: s,
        });
      }
    };
    next.src = imageUrl;
  }, [imageUrl]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;
    const width = wrap.clientWidth;
    const height = wrap.clientHeight || 520;
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, width, height);
    ctx.save();
    ctx.translate(view.x, view.y);
    ctx.scale(view.scale, view.scale);
    ctx.fillStyle = "#e8eef5";
    ctx.fillRect(0, 0, natural.w, natural.h);
    if (image?.complete && image.naturalWidth) {
      ctx.drawImage(image, 0, 0, natural.w, natural.h);
    }

    for (const zone of zones) {
      const poly = zone.polygon || [];
      if (poly.length < 3) continue;
      ctx.beginPath();
      poly.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.closePath();
      ctx.fillStyle = ZONE_COLORS[zone.zone_type] || "rgba(15,23,42,0.2)";
      ctx.strokeStyle = "#0B1F3A";
      ctx.lineWidth = 2 / view.scale;
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#0B1F3A";
      ctx.font = `${13 / view.scale}px sans-serif`;
      ctx.fillText(zone.name, poly[0][0] + 6 / view.scale, poly[0][1] + 16 / view.scale);
    }

    routes.forEach((route, index) => {
      const pts = route.points || [];
      if (pts.length < 2) return;
      const stroke = index % 2 === 0 ? "#1F8A70" : "#1D4ED8";
      if (showCorridor && route.width) {
        ctx.save();
        ctx.beginPath();
        pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
        ctx.strokeStyle = stroke;
        ctx.globalAlpha = 0.2;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.lineWidth = Number(route.width);
        ctx.stroke();
        ctx.restore();
      }
      ctx.beginPath();
      pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 3 / Math.max(view.scale, 0.3);
      ctx.stroke();
      ctx.fillStyle = stroke;
      ctx.font = `bold ${13 / view.scale}px sans-serif`;
      ctx.fillText(route.name, pts[0][0], pts[0][1] - 8 / view.scale);
    });

    if (highlightSegment?.p1 && highlightSegment?.p2) {
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(highlightSegment.p1[0], highlightSegment.p1[1]);
      ctx.lineTo(highlightSegment.p2[0], highlightSegment.p2[1]);
      ctx.strokeStyle = "#F59E0B";
      ctx.lineCap = "round";
      ctx.lineWidth = 10 / Math.max(view.scale, 0.3);
      ctx.globalAlpha = 0.75;
      ctx.stroke();
      ctx.restore();
      if (highlightSegment.x != null && highlightSegment.y != null) {
        ctx.beginPath();
        ctx.arc(highlightSegment.x, highlightSegment.y, 13 / view.scale, 0, Math.PI * 2);
        ctx.strokeStyle = "#BE123C";
        ctx.lineWidth = 3 / view.scale;
        ctx.stroke();
      }
    }

    const allSuggested = [...(suggestedRoutes || [])];
    if (suggestedRoute?.points?.length >= 2) {
      allSuggested.push({ ...suggestedRoute, primary: true, route_type: suggestedRoute.route_type || "truck" });
    }
    if (allSuggested.length > 0) {
      allSuggested.forEach((sr, srIdx) => {
        const spts = sr.points || [];
        if (spts.length < 2) return;
        const isPed = sr.route_type === "pedestrian";
        const color = isPed ? "#0284C7" : "#059669";
        const glow = isPed ? "rgba(2, 132, 199, 0.16)" : "rgba(16, 185, 129, 0.22)";
        const isPrimary = sr.primary || srIdx === 0;
        ctx.save();
        ctx.beginPath();
        spts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
        ctx.strokeStyle = glow;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.lineWidth = (isPrimary ? 20 : 12) / Math.max(view.scale, 0.35);
        ctx.stroke();

        ctx.beginPath();
        spts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
        ctx.strokeStyle = color;
        ctx.globalAlpha = isPrimary ? 1 : 0.72;
        ctx.setLineDash([10 / view.scale, 6 / view.scale]);
        ctx.lineWidth = (isPrimary ? 4 : 2.5) / Math.max(view.scale, 0.35);
        ctx.stroke();
        ctx.setLineDash([]);

        for (let i = 0; i < spts.length - 1; i += 1) {
          const [x1, y1] = spts[i];
          const [x2, y2] = spts[i + 1];
          const segLen = Math.hypot(x2 - x1, y2 - y1);
          if (segLen < 12) continue;
          const angle = Math.atan2(y2 - y1, x2 - x1);
          const mx = (x1 + x2) / 2;
          const my = (y1 + y2) / 2;
          const head = (isPrimary ? 10 : 7) / Math.max(view.scale, 0.35);
          ctx.beginPath();
          ctx.moveTo(mx + Math.cos(angle) * head, my + Math.sin(angle) * head);
          ctx.lineTo(mx + Math.cos(angle + 2.45) * head, my + Math.sin(angle + 2.45) * head);
          ctx.lineTo(mx + Math.cos(angle - 2.45) * head, my + Math.sin(angle - 2.45) * head);
          ctx.closePath();
          ctx.fillStyle = color;
          ctx.fill();
        }

        const drawEndpoint = (pt, text, fill) => {
          const r = 6 / view.scale;
          ctx.beginPath();
          ctx.arc(pt[0], pt[1], r, 0, Math.PI * 2);
          ctx.fillStyle = fill;
          ctx.fill();
          ctx.strokeStyle = "#fff";
          ctx.lineWidth = 1.8 / view.scale;
          ctx.stroke();
          ctx.font = `bold ${10.5 / view.scale}px sans-serif`;
          const padX = 5 / view.scale;
          const boxW = ctx.measureText(text).width + padX * 2;
          const boxH = 15 / view.scale;
          const bx = pt[0] + 8 / view.scale;
          const by = pt[1] - boxH / 2;
          ctx.fillStyle = fill;
          ctx.fillRect(bx, by, boxW, boxH);
          ctx.fillStyle = "#fff";
          ctx.fillText(text, bx + padX, by + 11 / view.scale);
        };
        if (sr.startLabel) drawEndpoint(spts[0], sr.startLabel, color);
        if (sr.endLabel) drawEndpoint(spts[spts.length - 1], sr.endLabel, "#0B1F3A");
        ctx.restore();
      });
    }

    for (const track of tracks) {
      const pts = (track.points || [])
        .map((p) => mapPoint(siteMap, p.cx, p.cy, trackDimensions?.w || 0, trackDimensions?.h || 0))
        .filter(Boolean);
      if (pts.length < 2) continue;
      const dim = highlightTrack && highlightTrack !== track.track_id;
      ctx.globalAlpha = dim ? 0.15 : 0.9;
      ctx.beginPath();
      pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.strokeStyle = track.class_name === "person" ? "#1F8A70" : "#C2410C";
      ctx.lineWidth = 2 / view.scale;
      ctx.stroke();
      ctx.globalAlpha = 1;
    }

    for (const pin of pins) {
      ctx.beginPath();
      ctx.arc(pin.x, pin.y, 6 / view.scale, 0, Math.PI * 2);
      ctx.fillStyle = "#0B1F3A";
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 1.5 / view.scale;
      ctx.stroke();
      ctx.fillStyle = "#0B1F3A";
      ctx.font = `${12 / view.scale}px sans-serif`;
      ctx.fillText(pin.label, pin.x + 8 / view.scale, pin.y + 4 / view.scale);
    }

    for (const marker of markers) {
      ctx.beginPath();
      ctx.arc(marker.x, marker.y, 7 / view.scale, 0, Math.PI * 2);
      ctx.fillStyle = marker.color || "#BE123C";
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2 / view.scale;
      ctx.stroke();
      if (marker.label) {
        ctx.fillStyle = "#9F1239";
        ctx.font = `bold ${11 / view.scale}px sans-serif`;
        ctx.fillText(marker.label, marker.x + 9 / view.scale, marker.y + 4 / view.scale);
      }
    }

    for (const det of imageDetections || []) {
      const wBox = (det.x2 || 0) - (det.x1 || 0);
      const hBox = (det.y2 || 0) - (det.y1 || 0);
      if (wBox <= 1 || hBox <= 1) continue;
      const isPerson = det.class_name === "person";
      const boxColor = isPerson ? "#0284C7" : "#D97706";
      ctx.save();
      ctx.strokeStyle = boxColor;
      ctx.lineWidth = 2.5 / view.scale;
      ctx.strokeRect(det.x1, det.y1, wBox, hBox);
      const confTxt = det.confidence != null ? ` ${Math.round(det.confidence * 100)}%` : "";
      const lbl = `${det.class_name}${confTxt}`;
      ctx.font = `bold ${11 / view.scale}px sans-serif`;
      const pad = 4 / view.scale;
      const tw = ctx.measureText(lbl).width + pad * 2;
      const th = 15 / view.scale;
      ctx.fillStyle = boxColor;
      ctx.fillRect(det.x1, Math.max(0, det.y1 - th), tw, th);
      ctx.fillStyle = "#fff";
      ctx.fillText(lbl, det.x1 + pad, Math.max(11 / view.scale, det.y1 - 4 / view.scale));
      ctx.restore();
    }

    if (draft.length) {
      ctx.beginPath();
      draft.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.strokeStyle = "#0B1F3A";
      ctx.setLineDash([6 / view.scale, 4 / view.scale]);
      ctx.lineWidth = 2 / view.scale;
      ctx.stroke();
      ctx.setLineDash([]);
      draft.forEach((p, idx) => {
        ctx.beginPath();
        ctx.arc(p[0], p[1], 5 / view.scale, 0, Math.PI * 2);
        ctx.fillStyle = "#1F8A70";
        ctx.fill();
        ctx.fillStyle = "#0B1F3A";
        ctx.font = `${11 / view.scale}px sans-serif`;
        ctx.fillText(String(idx + 1), p[0] + 6 / view.scale, p[1] - 4 / view.scale);
      });
    }
    ctx.restore();
  }, [image, siteMap, zones, routes, tracks, trackDimensions, pins, markers, imageDetections, draft, view, natural, highlightTrack, highlightSegment, suggestedRoute, suggestedRoutes, showCorridor]);

  function toWorld(event) {
    const rect = canvasRef.current.getBoundingClientRect();
    const x = (event.clientX - rect.left - view.x) / view.scale;
    const y = (event.clientY - rect.top - view.y) / view.scale;
    return [x, y];
  }

  function onPointerDown(event) {
    const [x, y] = toWorld(event);
    const hit = markers.find((m) => Math.hypot(m.x - x, m.y - y) < 12 / view.scale);
    if (hit && onMarkerClick) {
      onMarkerClick(hit);
      return;
    }
    if (tool === "pan") {
      drag.current = { sx: event.clientX, sy: event.clientY, vx: view.x, vy: view.y };
      return;
    }
    if (onImageClick) onImageClick([x, y], event);
  }

  function onPointerMove(event) {
    if (!drag.current) return;
    setView((current) => ({
      ...current,
      x: drag.current.vx + (event.clientX - drag.current.sx),
      y: drag.current.vy + (event.clientY - drag.current.sy),
    }));
  }

  function onWheel(event) {
    event.preventDefault();
    const factor = event.deltaY < 0 ? 1.1 : 0.9;
    setView((current) => ({ ...current, scale: Math.min(8, Math.max(0.15, current.scale * factor)) }));
  }

  function resetView() {
    const wrap = wrapRef.current;
    if (!wrap || !natural.w || !natural.h) {
      setView({ x: 0, y: 0, scale: 1 });
      return;
    }
    const fitScale = Math.min(1, (wrap.clientWidth - 20) / natural.w, ((wrap.clientHeight || 540) - 20) / natural.h);
    const s = Math.max(0.2, fitScale);
    setView({
      x: Math.max(0, (wrap.clientWidth - natural.w * s) / 2),
      y: Math.max(0, ((wrap.clientHeight || 540) - natural.h * s) / 2),
      scale: s,
    });
  }

  return (
    <div ref={wrapRef} className="relative h-[560px] overflow-hidden rounded-2xl border border-slate-200 bg-slate-100">
      <canvas
        ref={canvasRef}
        className={`h-full w-full ${tool === "pan" ? "cursor-grab" : "cursor-crosshair"}`}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={() => {
          drag.current = null;
        }}
        onPointerLeave={() => {
          drag.current = null;
        }}
        onWheel={onWheel}
      />
      {!imageUrl && (
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-sm text-slate-500">
          Upload an aerial image or use a video frame as the site background.
        </div>
      )}
      <div className="absolute top-3 right-3 flex gap-1">
        <button
          type="button"
          className="rounded-lg border border-slate-200 bg-white/95 px-2.5 py-1 text-xs font-semibold text-navy-900 shadow-sm hover:bg-slate-50"
          onClick={() => setView((c) => ({ ...c, scale: Math.min(8, c.scale * 1.2) }))}
        >
          +
        </button>
        <button
          type="button"
          className="rounded-lg border border-slate-200 bg-white/95 px-2.5 py-1 text-xs font-semibold text-navy-900 shadow-sm hover:bg-slate-50"
          onClick={() => setView((c) => ({ ...c, scale: Math.max(0.15, c.scale * 0.8) }))}
        >
          −
        </button>
        <button
          type="button"
          className="rounded-lg border border-slate-200 bg-white/95 px-2.5 py-1 text-xs font-semibold text-navy-900 shadow-sm hover:bg-slate-50"
          onClick={resetView}
        >
          Reset view
        </button>
      </div>
      <div className="absolute bottom-3 left-3 flex flex-wrap gap-2 rounded-lg bg-white/90 px-2.5 py-1 text-[11px] text-slate-600">
        <span className="flex items-center gap-1"><span className="h-2 w-3 bg-[#C2410C]" /> Vehicle path</span>
        <span className="flex items-center gap-1"><span className="h-2 w-3 bg-[#1F8A70]" /> Pedestrian path</span>
        <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#BE123C]" /> Conflict / Hazard</span>
        {(suggestedRoute?.points?.length >= 2 || suggestedRoutes?.length > 0) && (
          <>
            <span className="flex items-center gap-1 font-semibold text-emerald-700">
              <span className="h-2 w-3 bg-[#059669]" /> AI truck route
            </span>
            <span className="flex items-center gap-1 font-semibold text-sky-700">
              <span className="h-2 w-3 bg-[#0284C7]" /> AI people route
            </span>
          </>
        )}
      </div>
      <div className="absolute bottom-3 right-3 rounded-lg bg-white/90 px-2 py-1 text-xs text-slate-600">
        {siteMap?.coordinate_mode === "video_pixels"
          ? "Coordinates: video pixels"
          : siteMap?.homography
            ? "Coordinates: calibrated map pixels"
            : trackDimensions?.w
              ? "Coordinates: uncalibrated aerial (scaled estimate)"
              : "Coordinates: uncalibrated aerial image"}
      </div>
    </div>
  );
}
