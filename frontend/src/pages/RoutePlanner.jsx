import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiJson, formatStamp } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader } from "../components/ui";
import SiteCanvas from "../components/SiteCanvas";

export default function RoutePlanner() {
  const { siteId, videos, videoId, setVideoId, toast } = useApp();
  const [siteMap, setSiteMap] = useState(null);
  const [routes, setRoutes] = useState([]);
  const [zones, setZones] = useState([]);
  const [pins, setPins] = useState([]);
  const [accessPoints, setAccessPoints] = useState([]);
  const [inspections, setInspections] = useState([]);
  const [inspectionId, setInspectionId] = useState("");
  const [tracking, setTracking] = useState(null);
  const [draft, setDraft] = useState([]);
  const [name, setName] = useState("Route A");
  const [entrance, setEntrance] = useState("");
  const [destination, setDestination] = useState("");
  const [width, setWidth] = useState(24);
  const [editing, setEditing] = useState(null);
  const [selected, setSelected] = useState([]);
  const [result, setResult] = useState(null);
  const [highlightSeg, setHighlightSeg] = useState(null);
  const [drawing, setDrawing] = useState(false);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    const [mapData, routeData, zoneData, pinData, apData, inspData] = await Promise.all([
      api(`/api/sites/${siteId}/map`),
      api(`/api/sites/${siteId}/routes`),
      api(`/api/sites/${siteId}/zones`),
      api(`/api/sites/${siteId}/pins`),
      api(`/api/sites/${siteId}/access-points`).catch(() => ({ access_points: [] })),
      api(`/api/inspections?site_id=${siteId}`),
    ]);
    setSiteMap(mapData.map);
    setRoutes(routeData.routes);
    setSelected((curr) => {
      const valid = curr.filter((id) => routeData.routes.some((r) => r.id === id));
      return valid.length ? valid : routeData.routes.map((r) => r.id);
    });
    setZones(zoneData.zones);
    setPins(pinData.pins.filter((p) => p.space === "map2d"));
    setAccessPoints(apData.access_points || []);
    setInspections(inspData.inspections);
    const candidateVideoId =
      (videoId && videos.find((v) => v.id === videoId && v.status === "analysed")?.id) ||
      videos.find((v) => v.status === "analysed")?.id ||
      videoId;
    if (candidateVideoId) {
      if (candidateVideoId !== videoId) setVideoId(candidateVideoId);
      try {
        setTracking(await api(`/api/videos/${candidateVideoId}/tracking`));
      } catch {
        setTracking(null);
      }
    } else {
      setTracking(null);
    }
  }, [siteId, videoId, videos, setVideoId]);

  useEffect(() => {
    if (siteId) load().catch((error) => toast(error.message, "error"));
  }, [siteId, videoId, load, toast]);

  async function saveRoute() {
    try {
      const payload = {
        name,
        entrance,
        destination,
        points: draft,
        width: Number(width),
        inspection_id: inspectionId ? Number(inspectionId) : null,
      };
      if (editing) {
        await apiJson(`/api/routes/${editing}`, "PUT", payload);
      } else {
        const created = await apiJson(`/api/sites/${siteId}/routes`, "POST", payload);
        setSelected((current) => [...current, created.id]);
        const nextIdx = routes.length + 1;
        setName(`Route ${String.fromCharCode(65 + (nextIdx % 26))}`);
      }
      setDraft([]);
      setEditing(null);
      setDrawing(false);
      await load();
      toast("Route saved.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function compare() {
    const routeIdsToCompare = selected.length ? selected : routes.map((r) => r.id);
    const targetVideoId = tracking?.video_id || videoId;
    if (!routeIdsToCompare.length) return toast("Draw and save at least one route first.", "error");
    if (!targetVideoId) return toast("Upload and analyse a drone video first.", "error");
    try {
      setHighlightSeg(null);
      const saved = await apiJson("/api/routes/compare", "POST", {
        site_id: siteId,
        video_id: targetVideoId,
        route_ids: routeIdsToCompare,
        inspection_id: inspectionId ? Number(inspectionId) : null,
      });
      setResult(saved.results);
      toast("Comparison calculated from stored tracks.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  const markers = [];
  for (const route of result?.routes || []) {
    for (const hit of route.crossings || []) {
      markers.push({
        ...hit,
        kind: "crossing",
        route_name: route.route_name,
        label: `#${hit.track_id}`,
      });
    }
    for (const conflict of route.pedestrian_conflicts || []) {
      markers.push({
        ...conflict,
        kind: "proximity",
        route_name: route.route_name,
        label: `P#${conflict.track_id}`,
        color: "#D97706",
      });
    }
  }
  const showTracks = siteMap?.coordinate_mode === "video_pixels" || siteMap?.homography;
  const entranceOptions = pins.filter((p) => ["entrance", "exit", "label"].includes(p.pin_type)).map((p) => p.label);

  return (
    <div>
      <PageHeader
        title="Route Planner"
        subtitle="Draw walking routes on the site map and compare them with observed vehicle trajectories. Counts come from the selected video's tracking data."
      />
      {!siteMap?.image_url ? (
        <EmptyState title="Map required" body="Upload an aerial image or set a video frame on the Site Map page before drawing routes." />
      ) : (
        <>
          {accessPoints.length > 0 && (
            <section className="card mb-3 p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-navy-900">Marked access points (entrances &amp; exits)</h2>
                <span className="text-xs text-slate-500">Review blocked access points and select an alternate clear entrance.</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {accessPoints.map((ap) => (
                  <div
                    key={ap.id}
                    className={`flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs ${
                      ap.blocked ? "border-rose-200 bg-rose-50" : "border-slate-200 bg-slate-50"
                    }`}
                  >
                    <span className="font-semibold">{ap.label}</span>
                    <span className="text-slate-500">({ap.pin_type})</span>
                    <Badge tone={ap.blocked ? "rose" : "green"}>{ap.blocked ? "Blocked" : "Clear"}</Badge>
                    {ap.blocked_reason && <span className="text-rose-700">{ap.blocked_reason}</span>}
                    <button
                      type="button"
                      className="font-semibold text-mint-500 hover:underline"
                      onClick={() => setEntrance(ap.label)}
                    >
                      Use entrance
                    </button>
                    <button
                      type="button"
                      className="font-semibold text-navy-900 hover:underline"
                      onClick={() => setDestination(ap.label)}
                    >
                      Use exit/dest
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}

          <div className="card mb-3 grid gap-3 p-4 md:grid-cols-5">
            <div>
              <label className="label">Route name</label>
              <input className="field" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <label className="label">Starting entrance</label>
              <input
                className="field"
                list="site-entrances"
                placeholder="e.g. North Gate"
                value={entrance}
                onChange={(e) => setEntrance(e.target.value)}
              />
              <datalist id="site-entrances">
                {entranceOptions.map((opt) => (
                  <option key={opt} value={opt} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="label">Destination</label>
              <input
                className="field"
                list="site-entrances"
                placeholder="e.g. Bay 2 Staging"
                value={destination}
                onChange={(e) => setDestination(e.target.value)}
              />
            </div>
            <div>
              <label className="label">Corridor width (px)</label>
              <input className="field" type="number" min="4" value={width} onChange={(e) => setWidth(e.target.value)} />
            </div>
            <div>
              <label className="label">Link inspection (optional)</label>
              <select className="field" value={inspectionId} onChange={(e) => setInspectionId(e.target.value)}>
                <option value="">None</option>
                {inspections.map((insp) => (
                  <option key={insp.id} value={insp.id}>
                    {insp.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-wrap items-center gap-2 md:col-span-5">
              <button
                className={`btn-ghost ${drawing ? "ring-2 ring-mint-500" : ""}`}
                onClick={() => {
                  setDrawing(true);
                  setEditing(null);
                  setDraft([]);
                }}
              >
                {drawing ? "Drawing on map…" : "Draw route"}
              </button>
              <button className="btn-primary" disabled={draft.length < 2} onClick={saveRoute}>
                {editing ? "Update route" : "Save route"}
              </button>
              <button className="btn-ghost" disabled={!draft.length} onClick={() => setDraft((current) => current.slice(0, -1))}>
                Undo point
              </button>
              {drawing && (
                <button
                  className="btn-ghost"
                  onClick={() => {
                    setDrawing(false);
                    setEditing(null);
                    setDraft([]);
                  }}
                >
                  Cancel
                </button>
              )}
              <button className="btn-navy" disabled={!routes.length || (!tracking && !videoId)} onClick={compare}>
                Compare selected ({selected.length || routes.length})
              </button>
              {highlightSeg && (
                <button className="btn-ghost" onClick={() => setHighlightSeg(null)}>
                  Clear section highlight
                </button>
              )}
            </div>
          </div>
          <SiteCanvas
            imageUrl={siteMap.image_url}
            siteMap={siteMap}
            zones={zones}
            routes={routes}
            pins={pins}
            tracks={tracking?.tracks || []}
            trackDimensions={tracking ? { w: tracking.width, h: tracking.height } : null}
            draft={draft}
            markers={markers}
            highlightSegment={highlightSeg}
            showCorridor
            tool={drawing ? "draw" : "pan"}
            onImageClick={(point) => drawing && setDraft((current) => [...current, point])}
            onMarkerClick={(marker) => {
              if (marker.segment_p1 && marker.segment_p2) {
                setHighlightSeg({ p1: marker.segment_p1, p2: marker.segment_p2, x: marker.x, y: marker.y });
              }
              if (marker.explanation) toast(marker.explanation, "info");
            }}
          />
          {!showTracks && tracking && (
            <p className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              Aerial image is not calibrated with 4 point pairs yet — showing proportional scaled tracks as an estimate. Calibrate on Site Map for perspective accuracy.
            </p>
          )}
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            {routes.map((route) => (
              <article key={route.id} className="card p-3">
                <label className="flex items-center gap-2 font-semibold">
                  <input
                    type="checkbox"
                    checked={selected.includes(route.id)}
                    onChange={(e) =>
                      setSelected((current) =>
                        e.target.checked ? [...current, route.id] : current.filter((id) => id !== route.id)
                      )
                    }
                  />
                  {route.name}
                </label>
                <p className="text-xs text-slate-500">
                  {route.entrance || route.destination ? `${route.entrance || "?"} → ${route.destination || "?"} · ` : ""}
                  {route.points.length} points · width {route.width}px
                </p>
                <div className="mt-2 flex gap-2">
                  <button
                    className="btn-ghost"
                    onClick={() => {
                      setEditing(route.id);
                      setName(route.name);
                      setEntrance(route.entrance || "");
                      setDestination(route.destination || "");
                      setWidth(route.width);
                      setDraft(route.points);
                      setDrawing(true);
                    }}
                  >
                    Edit
                  </button>
                  <button className="btn-danger" onClick={() => api(`/api/routes/${route.id}`, { method: "DELETE" }).then(load)}>
                    Delete
                  </button>
                </div>
              </article>
            ))}
          </div>
          {result && (
            <section className="card mt-4 space-y-4 overflow-x-auto p-4">
              <div>
                <h2 className="font-semibold">Route comparison results</h2>
                <p className="text-xs text-slate-500">
                  {result.routes?.[0]?.units?.note} Coordinate mode: {result.coordinate_mode}. Vehicle tracks used: {result.vehicle_track_count}.
                </p>
                {result.calibration_note && (
                  <p className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                    {result.calibration_note}
                  </p>
                )}
              </div>
              {result.recommendation && (
                <div className="rounded-2xl border border-mint-400 bg-mint-100/70 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-sm font-bold text-navy-900">
                      {result.recommendation.summary}
                    </div>
                    <Badge tone={result.recommendation.requires_verification ? "amber" : "green"}>
                      {result.recommendation.requires_verification ? "Recommended · Verify on site" : "Best route to move"}
                    </Badge>
                  </div>
                  <ul className="mt-2 flex flex-wrap gap-2 text-xs text-navy-900">
                    {(result.recommendation.reasons || []).map((reason, i) => (
                      <li key={i} className="rounded-lg bg-white/80 px-2.5 py-1">
                        {reason}
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-xs text-slate-600">{result.recommendation.note}</p>
                </div>
              )}
              <table className="data">
                <thead>
                  <tr>
                    <th>Route</th>
                    <th>Path</th>
                    <th>Vehicle crossings</th>
                    <th>Pedestrian conflicts</th>
                    <th>Warning overlap (s)</th>
                    <th>Restricted zones</th>
                    <th>Verification items</th>
                  </tr>
                </thead>
                <tbody>
                  {result.routes.map((route) => {
                    const isBest = result.recommendation?.recommended_route_id === route.route_id;
                    return (
                      <tr key={route.route_id} className={isBest ? "bg-mint-100/40" : ""}>
                        <td className="font-medium">
                          {route.route_name}{" "}
                          {isBest && <Badge tone="green">Recommended</Badge>}
                        </td>
                        <td>{route.entrance || route.destination ? `${route.entrance || "—"} → ${route.destination || "—"}` : "—"}</td>
                        <td>{route.observed_vehicle_crossings}</td>
                        <td>{route.potential_pedestrian_conflicts}</td>
                        <td>{route.warning_area_overlap_seconds}</td>
                        <td>{route.restricted_zones_intersected}</td>
                        <td>{route.sections_requiring_verification?.length || 0}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>

              <div className="grid gap-3 md:grid-cols-2">
                {result.routes.map((route) => (
                  <div key={route.route_id} className="rounded-xl bg-slate-50 p-3 text-xs">
                    <div className="font-semibold text-navy-900">{route.route_name} — sections requiring verification</div>
                    {route.sections_requiring_verification?.length ? (
                      <ul className="mt-1 list-disc pl-4 space-y-1 text-slate-700">
                        {route.sections_requiring_verification.map((sec, idx) => (
                          <li key={idx}>{sec.reason}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-1 text-slate-500">No zone intersections or crossings flagged on this route.</p>
                    )}
                  </div>
                ))}
              </div>

              <div>
                <h3 className="mb-2 text-sm font-semibold">Route flags &amp; explanations</h3>
                <ul className="space-y-2 text-sm">
                  {result.routes.flatMap((route) => [
                    ...(route.crossings || []).map((hit, index) => (
                      <li key={`c-${route.route_id}-${index}`} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2">
                        <span>
                          {hit.explanation || `${route.route_name}: ${hit.class_name} #${hit.track_id} at ${formatStamp(hit.timestamp)}`}
                        </span>
                        <span className="flex gap-2">
                          {hit.segment_p1 && hit.segment_p2 && (
                            <button
                              type="button"
                              className="btn-ghost py-1 text-xs"
                              onClick={() => {
                                setHighlightSeg({ p1: hit.segment_p1, p2: hit.segment_p2, x: hit.x, y: hit.y });
                                window.scrollTo({ top: 0, behavior: "smooth" });
                              }}
                            >
                              Highlight section on map
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn-primary py-1 text-xs"
                            onClick={() => navigate(`/analysis?video=${videoId}&t=${hit.timestamp || 0}&track=${hit.track_id || ""}`)}
                          >
                            View in video
                          </button>
                        </span>
                      </li>
                    )),
                    ...(route.pedestrian_conflicts || []).map((conf, index) => (
                      <li key={`p-${route.route_id}-${index}`} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-amber-50 px-3 py-2">
                        <span>{conf.explanation || `Pedestrian proximity on ${route.route_name} at ${formatStamp(conf.timestamp)}`}</span>
                        <button
                          type="button"
                          className="btn-primary py-1 text-xs"
                          onClick={() => navigate(`/analysis?video=${videoId}&t=${conf.timestamp || 0}&track=${conf.track_id || ""}`)}
                        >
                          View in video
                        </button>
                      </li>
                    )),
                  ])}
                  {result.routes.every((r) => !(r.crossings?.length || r.pedestrian_conflicts?.length)) && (
                    <li className="text-sm text-slate-500">No vehicle crossings or proximity conflicts flagged on the selected routes.</li>
                  )}
                </ul>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
