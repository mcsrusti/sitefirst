import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, apiJson, formatStamp, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";
import SiteCanvas, { mapPoint } from "../components/SiteCanvas";

const ZONE_TYPES = ["restricted", "excavation", "loading", "machinery", "blocked_entrance", "pedestrian_only", "warning"];
const PIN_TYPES = ["inspection", "entrance", "exit", "loading", "label"];

export default function SiteMapPage() {
  const { siteId, videoId, toast } = useApp();
  const [siteMap, setSiteMap] = useState(null);
  const [zones, setZones] = useState([]);
  const [pins, setPins] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [hazards, setHazards] = useState([]);
  const [tracking, setTracking] = useState(null);
  const [tool, setTool] = useState("pan");
  const [draft, setDraft] = useState([]);
  const [zoneName, setZoneName] = useState("Restricted area");
  const [zoneType, setZoneType] = useState("restricted");
  const [pinType, setPinType] = useState("entrance");
  const [pinLabel, setPinLabel] = useState("Entrance");
  const [pairs, setPairs] = useState([]);
  const [videoPoint, setVideoPoint] = useState(null);
  const [frameTimestamp, setFrameTimestamp] = useState(0);
  const [frameUrl, setFrameUrl] = useState("");
  const [meters, setMeters] = useState("");
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const load = useCallback(async () => {
    const [mapData, zoneData, pinData, routeData, hazardData] = await Promise.all([
      api(`/api/sites/${siteId}/map`),
      api(`/api/sites/${siteId}/zones`),
      api(`/api/sites/${siteId}/pins`),
      api(`/api/sites/${siteId}/routes`),
      api(`/api/hazards?site_id=${siteId}${videoId ? `&video_id=${videoId}` : ""}`),
    ]);
    setSiteMap(mapData.map);
    setZones(zoneData.zones);
    setPins(pinData.pins.filter((pin) => pin.space === "map2d"));
    setRoutes(routeData.routes);
    setHazards(hazardData.hazards);
    if (videoId) {
      try {
        setTracking(await api(`/api/videos/${videoId}/tracking`));
      } catch {
        setTracking(null);
      }
    } else {
      setTracking(null);
    }
  }, [siteId, videoId]);

  useEffect(() => {
    if (!siteId) return;
    load().catch((error) => toast(error.message, "error"));
  }, [siteId, videoId, load, toast]);

  async function uploadImage(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    try {
      const data = await api(`/api/sites/${siteId}/map`, { method: "POST", body });
      setSiteMap(data.map);
      toast("Aerial image saved. Calibrate it before overlaying video tracks.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function useFrame() {
    if (!videoId) return toast("Select a video in the header footage list first.", "error");
    try {
      const data = await apiJson(`/api/sites/${siteId}/map/from-frame`, "POST", {
        video_id: videoId,
        timestamp: Number(frameTimestamp) || 0,
      });
      setSiteMap(data.map);
      toast("Map background is a video frame. Tracks use the same pixel coordinates.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function onClick(point) {
    if (tool === "zone") setDraft((current) => [...current, point]);
    if (tool === "cal-map") {
      if (videoPoint) {
        setPairs((current) => [...current, { vx: videoPoint[0], vy: videoPoint[1], mx: point[0], my: point[1] }]);
        setVideoPoint(null);
        setDraft([]);
        toast("Point pair added. Pick the next point on the video frame.", "success");
      } else {
        setDraft([point]);
        toast("Map point selected. Click the matching point on the video frame.", "info");
      }
    }
    if (tool === "pin") {
      apiJson(`/api/sites/${siteId}/pins`, "POST", {
        label: pinLabel || pinType,
        pin_type: pinType,
        x: point[0],
        y: point[1],
        space: "map2d",
      })
        .then(() => {
          toast("Pin added.", "success");
          return load();
        })
        .catch((error) => toast(error.message, "error"));
    }
  }

  async function saveZone() {
    try {
      await apiJson(`/api/sites/${siteId}/zones`, "POST", { name: zoneName, zone_type: zoneType, polygon: draft });
      setDraft([]);
      setTool("pan");
      await load();
      toast("Zone saved.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function evaluate() {
    try {
      const data = await apiJson(`/api/sites/${siteId}/evaluate`, "POST", { video_id: videoId });
      await load();
      toast(`Flagged ${data.events.length} zone entries for review.`, "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function reviewHazard(hazard, status) {
    try {
      await apiJson(`/api/hazards/${hazard.id}`, "PUT", { status });
      await load();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function saveCalibration() {
    try {
      const data = await apiJson(`/api/sites/${siteId}/calibration`, "POST", { pairs, meters_per_pixel: meters || null });
      setSiteMap(data.map);
      setPairs([]);
      setDraft([]);
      setTool("pan");
      toast("Homography saved. Tracks can now be drawn on the aerial image.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  const showTracks = siteMap?.coordinate_mode === "video_pixels" || siteMap?.homography;
  const tracks = tracking?.tracks || [];

  const conflictMarkers = [];
  for (const h of hazards) {
    if (h.x == null || h.y == null || h.status === "dismissed") continue;
    let pt = null;
    if (String(h.event_type).startsWith("zone_")) {
      pt = [h.x, h.y];
    } else {
      pt = mapPoint(siteMap, h.x, h.y, tracking?.width || 0, tracking?.height || 0);
    }
    if (pt) {
      conflictMarkers.push({
        x: pt[0],
        y: pt[1],
        timestamp: h.timestamp,
        track_id: h.track_id,
        video_id: h.video_id,
        label: `#${h.track_id ?? ""}`,
        color: h.status === "confirmed" ? "#B91C1C" : "#BE123C",
      });
    }
  }
  const focusX = searchParams.get("x");
  const focusY = searchParams.get("y");
  if (focusX != null && focusY != null && !Number.isNaN(Number(focusX)) && !Number.isNaN(Number(focusY))) {
    conflictMarkers.push({
      x: Number(focusX),
      y: Number(focusY),
      label: "Timeline event",
      color: "#2563EB",
    });
  }

  return (
    <div>
      <PageHeader
        title="Site Map"
        subtitle="Trajectories stay in video pixels until you use a frame as the background or calibrate an aerial image with four or more point pairs."
        actions={
          <div className="flex items-center gap-2">
            {siteMap?.version_num && <Badge tone="navy">Map v{siteMap.version_num}</Badge>}
            <button className="btn-ghost" onClick={() => navigate("/surveys")}>Compare surveys</button>
          </div>
        }
      />
      {!siteId ? (
        <EmptyState title="No site" body="Register a site first." />
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <label className="btn-ghost cursor-pointer">
              Upload aerial image
              <input className="hidden" type="file" accept="image/*" onChange={uploadImage} />
            </label>
            <div className="flex items-center gap-1">
              <input
                className="field w-20"
                type="number"
                min="0"
                step="0.5"
                title="Frame timestamp (seconds)"
                value={frameTimestamp}
                onChange={(e) => setFrameTimestamp(e.target.value)}
              />
              <button className="btn-ghost" onClick={useFrame}>
                Use video frame (s)
              </button>
            </div>
            <button className={`btn-ghost ${tool === "pan" ? "ring-2 ring-mint-500" : ""}`} onClick={() => setTool("pan")}>
              Pan
            </button>
            <button className={`btn-ghost ${tool === "pin" ? "ring-2 ring-mint-500" : ""}`} onClick={() => setTool("pin")}>
              Add pin
            </button>
            <button
              className={`btn-ghost ${tool === "zone" ? "ring-2 ring-mint-500" : ""}`}
              onClick={() => {
                setTool("zone");
                setDraft([]);
              }}
            >
              Draw zone
            </button>
            <button className="btn-primary" disabled={!videoId} onClick={evaluate}>
              Compare tracks with zones
            </button>
          </div>
          <div className="mb-3 grid gap-2 md:grid-cols-4">
            <input className="field" value={pinLabel} onChange={(e) => setPinLabel(e.target.value)} placeholder="Pin label" />
            <select className="field" value={pinType} onChange={(e) => setPinType(e.target.value)}>
              {PIN_TYPES.map((type) => (
                <option key={type}>{type}</option>
              ))}
            </select>
            <input className="field" value={zoneName} onChange={(e) => setZoneName(e.target.value)} placeholder="Zone name" />
            <select className="field" value={zoneType} onChange={(e) => setZoneType(e.target.value)}>
              {ZONE_TYPES.map((type) => (
                <option key={type}>{type}</option>
              ))}
            </select>
          </div>
          {tool === "zone" && (
            <div className="mb-3 flex flex-wrap gap-2">
              <button className="btn-primary" onClick={saveZone} disabled={draft.length < 3}>
                Save zone ({draft.length} points)
              </button>
              <button className="btn-ghost" onClick={() => setDraft((c) => c.slice(0, -1))} disabled={!draft.length}>
                Undo point
              </button>
              <button className="btn-ghost" onClick={() => setDraft([])}>
                Clear draft
              </button>
            </div>
          )}
          <SiteCanvas
            imageUrl={siteMap?.image_url}
            siteMap={siteMap}
            zones={zones}
            routes={routes}
            pins={pins}
            tracks={tracks}
            trackDimensions={tracking ? { w: tracking.width, h: tracking.height } : null}
            markers={conflictMarkers}
            draft={tool === "zone" || tool === "cal-map" ? draft : []}
            tool={tool === "pan" ? "pan" : "draw"}
            onImageClick={onClick}
            onMarkerClick={(marker) => {
              if (marker.timestamp != null) {
                navigate(`/analysis?video=${marker.video_id || videoId}&t=${marker.timestamp}&track=${marker.track_id || ""}`);
              }
            }}
          />
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <section className="card p-4">
              <h2 className="font-semibold">Zones and pins</h2>
              <ul className="mt-2 space-y-1 text-sm">
                {zones.map((zone) => (
                  <li key={zone.id} className="flex justify-between">
                    <span>
                      {zone.name} · <span className="text-slate-500">{titleCase(zone.zone_type)}</span>
                    </span>
                    <button className="text-rose-700" onClick={() => api(`/api/zones/${zone.id}`, { method: "DELETE" }).then(load)}>
                      Delete
                    </button>
                  </li>
                ))}
                {pins.map((pin) => (
                  <li key={pin.id} className="flex justify-between">
                    <span>
                      {pin.label} · <span className="text-slate-500">{pin.pin_type}</span>
                    </span>
                    <button className="text-rose-700" onClick={() => api(`/api/pins/${pin.id}`, { method: "DELETE" }).then(load)}>
                      Delete
                    </button>
                  </li>
                ))}
                {!zones.length && !pins.length && <li className="text-slate-500">Nothing drawn yet.</li>}
              </ul>
            </section>
            <section className="card p-4">
              <h2 className="font-semibold">Point calibration</h2>
              <p className="mt-1 text-xs text-slate-500">
                Click a landmark on the video frame, then click the matching point on the aerial map. Add at least four pairs. This does not invent GPS.
              </p>
              <div className="mt-2 flex gap-2">
                <button
                  className="btn-ghost"
                  onClick={() => videoId && setFrameUrl(`/api/videos/${videoId}/frame?t=${Number(frameTimestamp) || 0}&n=${Date.now()}`)}
                >
                  Load reference frame
                </button>
                <input
                  className="field"
                  placeholder="Metres per pixel (optional)"
                  value={meters}
                  onChange={(e) => setMeters(e.target.value)}
                />
              </div>
              {frameUrl && (
                <img
                  alt="Video frame for calibration"
                  src={frameUrl}
                  className="mt-2 max-h-48 cursor-crosshair rounded-xl border border-slate-200"
                  onClick={(event) => {
                    const rect = event.currentTarget.getBoundingClientRect();
                    const scaleX = event.currentTarget.naturalWidth / rect.width;
                    const scaleY = event.currentTarget.naturalHeight / rect.height;
                    const vp = [(event.clientX - rect.left) * scaleX, (event.clientY - rect.top) * scaleY];
                    if (draft.length && tool === "cal-map") {
                      const mp = draft[draft.length - 1];
                      setPairs((current) => [...current, { vx: vp[0], vy: vp[1], mx: mp[0], my: mp[1] }]);
                      setDraft([]);
                      setVideoPoint(null);
                      toast("Point pair added.", "success");
                    } else {
                      setVideoPoint(vp);
                      setTool("cal-map");
                      toast("Now click the matching point on the aerial map.", "info");
                    }
                  }}
                />
              )}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="text-xs text-slate-600">
                  {videoPoint
                    ? `Selected video point (${videoPoint[0].toFixed(0)}, ${videoPoint[1].toFixed(0)}) — click aerial map to pair`
                    : "Click reference frame to start a pair"}
                </span>
                {pairs.length > 0 && (
                  <button className="text-xs text-rose-700" onClick={() => setPairs((c) => c.slice(0, -1))}>
                    Remove last pair
                  </button>
                )}
              </div>
              <ul className="mt-2 text-xs text-slate-600">
                {pairs.map((pair, index) => (
                  <li key={index}>
                    #{index + 1} video ({pair.vx.toFixed(0)}, {pair.vy.toFixed(0)}) → map ({pair.mx.toFixed(0)}, {pair.my.toFixed(0)})
                  </li>
                ))}
              </ul>
              <div className="mt-2 flex gap-2">
                <button className="btn-navy" disabled={pairs.length < 4} onClick={saveCalibration}>
                  Save homography ({pairs.length}/4+)
                </button>
                <button
                  className="btn-ghost"
                  onClick={() => api(`/api/sites/${siteId}/calibration`, { method: "DELETE" }).then((d) => setSiteMap(d.map))}
                >
                  Clear calibration
                </button>
              </div>
            </section>
          </div>
          {hazards.length > 0 && (
            <section className="card mt-4 p-4">
              <h2 className="mb-2 font-semibold">Zone entries &amp; potential conflict events</h2>
              <div className="table-wrap max-h-72 overflow-auto">
                <table className="data">
                  <thead>
                    <tr>
                      <th>Event</th>
                      <th>Track</th>
                      <th>Time</th>
                      <th>Status</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {hazards.map((h) => (
                      <tr key={h.id}>
                        <td>{titleCase(h.event_type)}{h.details?.zone_name ? ` (${h.details.zone_name})` : ""}</td>
                        <td>#{h.track_id ?? "—"} {h.class_name || ""}</td>
                        <td>{formatStamp(h.timestamp)}{h.end_timestamp != null ? ` – ${formatStamp(h.end_timestamp)}` : ""}</td>
                        <td><Badge tone={statusTone(h.status)}>{h.status}</Badge></td>
                        <td className="space-x-2">
                          <button
                            className="btn-ghost"
                            onClick={() => navigate(`/analysis?video=${h.video_id || videoId}&t=${h.timestamp || 0}&track=${h.track_id || ""}`)}
                          >
                            View evidence
                          </button>
                          {h.status === "open" && (
                            <>
                              <button className="btn-ghost" onClick={() => reviewHazard(h, "confirmed")}>Confirm</button>
                              <button className="btn-ghost" onClick={() => reviewHazard(h, "dismissed")}>Dismiss</button>
                            </>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
