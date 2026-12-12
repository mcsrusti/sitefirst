import { useCallback, useEffect, useState } from "react";
import { api, apiJson, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader } from "../components/ui";
import SiteCanvas from "../components/SiteCanvas";

export default function SurveyCompare() {
  const { siteId, videos, videoId, toast } = useApp();
  const [surveys, setSurveys] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [zones, setZones] = useState([]);
  const [pins, setPins] = useState([]);
  const [aiSurvey, setAiSurvey] = useState(null);
  const [aiError, setAiError] = useState("");
  const [aiSurveyId, setAiSurveyId] = useState("");
  const [surveyorSurveyId, setSurveyorSurveyId] = useState("");
  const [selectedVideoId, setSelectedVideoId] = useState("");

  // Blank surveyor route drawing state
  const [draft, setDraft] = useState([]);
  const [routeName, setRouteName] = useState("Surveyor Route 1");
  const [routeType, setRouteType] = useState("truck");
  const [entrance, setEntrance] = useState("");
  const [destination, setDestination] = useState("");
  const [width, setWidth] = useState(26);
  const [showSavedOnBlank, setShowSavedOnBlank] = useState(true);

  // Verification / approval state
  const [approverName, setApproverName] = useState("Site Supervisor");
  const [approvalNotes, setApprovalNotes] = useState({});
  const [comparing, setComparing] = useState(false);

  const [uploadForm, setUploadForm] = useState({ label: "", source_name: "", capture_date: "" });
  const [uploadFile, setUploadFile] = useState(null);

  const load = useCallback(async () => {
    if (!siteId) return;
    const params = new URLSearchParams();
    if (selectedVideoId) params.set("video_id", selectedVideoId);
    if (aiSurveyId) params.set("survey_id", aiSurveyId);
    const qs = params.toString() ? `?${params.toString()}` : "";

    const [surveyData, routeData, zoneData, pinData, aiData] = await Promise.all([
      api(`/api/sites/${siteId}/surveys`),
      api(`/api/sites/${siteId}/routes`),
      api(`/api/sites/${siteId}/zones`),
      api(`/api/sites/${siteId}/pins?space=map2d`),
      api(`/api/sites/${siteId}/ai-survey${qs}`)
        .then((res) => {
          setAiError("");
          return res;
        })
        .catch((err) => {
          setAiError(
            err.status === 404
              ? "Backend API '/api/sites/.../ai-survey' returned 404. Restart the Flask backend (start-backend.ps1) so it loads the updated code."
              : err.message
          );
          return null;
        }),
    ]);
    const list = surveyData.surveys || [];
    setSurveys(list);
    const rList = routeData.routes || [];
    setRoutes(rList);
    setZones(zoneData.zones || []);
    setPins(pinData.pins || []);
    setAiSurvey(aiData);

    const surveyorCount = rList.filter((r) => (r.source || "surveyor") === "surveyor").length;
    setRouteName((curr) => (curr.startsWith("Surveyor Route ") ? `Surveyor Route ${surveyorCount + 1}` : curr));

    if (list.length > 0) {
      setAiSurveyId((curr) => (curr && list.some((s) => String(s.id) === String(curr)) ? curr : String(list[0].id)));
      setSurveyorSurveyId((curr) => (curr && list.some((s) => String(s.id) === String(curr)) ? curr : String(list[0].id)));
    }
  }, [siteId, selectedVideoId, aiSurveyId]);

  useEffect(() => {
    if (videoId) setSelectedVideoId(String(videoId));
    else {
      const analysed = videos.find((v) => v.status === "analysed");
      if (analysed) setSelectedVideoId(String(analysed.id));
    }
  }, [videoId, videos]);

  useEffect(() => {
    load().catch((err) => toast(err.message, "error"));
  }, [load, toast]);

  async function uploadSurvey(event) {
    event.preventDefault();
    if (!uploadFile) return toast("Choose an aerial image to upload.", "error");
    const body = new FormData();
    body.append("file", uploadFile);
    if (uploadForm.label) body.append("label", uploadForm.label);
    if (uploadForm.source_name) body.append("source_name", uploadForm.source_name);
    if (uploadForm.capture_date) body.append("capture_date", uploadForm.capture_date);
    try {
      await api(`/api/sites/${siteId}/map`, { method: "POST", body });
      setUploadFile(null);
      setUploadForm({ label: "", source_name: "", capture_date: "" });
      event.target.reset();
      await load();
      toast("Aerial survey uploaded.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function saveDrawnRouteAndRecompare() {
    if (draft.length < 2) return toast("Click at least 2 points on the blank Surveyor map to draw a route.", "error");
    if (!routeName.trim()) return toast("Enter a route name.", "error");
    setComparing(true);
    try {
      await apiJson(`/api/sites/${siteId}/routes`, "POST", {
        name: routeName.trim(),
        route_type: routeType,
        source: "surveyor",
        entrance,
        destination,
        points: draft,
        width: Number(width) || 26,
      });
      setDraft([]);
      setEntrance("");
      setDestination("");
      await load();
      toast("Route saved and automatically re-compared by AI.", "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setComparing(false);
    }
  }

  async function adoptAiCandidate(candidate) {
    setComparing(true);
    try {
      await apiJson(`/api/sites/${siteId}/routes`, "POST", {
        name: candidate.route_name,
        route_type: candidate.route_type || "truck",
        source: "ai",
        entrance: candidate.start?.label || "",
        destination: candidate.end?.label || "",
        points: candidate.points,
        width: 26,
      });
      await load();
      toast(`Saved "${candidate.route_name}" for verification & approval.`, "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setComparing(false);
    }
  }

  async function submitApproval(routeId, approvalStatus) {
    if (!approverName.trim()) {
      return toast("Enter your verifier / surveyor name first.", "error");
    }
    try {
      await apiJson(`/api/routes/${routeId}/approve`, "POST", {
        approval_status: approvalStatus,
        approved_by: approverName.trim(),
        approval_notes: approvalNotes[routeId] || "",
      });
      await load();
      toast(`Route marked ${approvalStatus.replace("_", " ")}.`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function deleteRoute(routeId) {
    try {
      await api(`/api/routes/${routeId}`, { method: "DELETE" });
      await load();
      toast("Route removed.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  const aiSurveyObj = surveys.find((s) => String(s.id) === String(aiSurveyId)) || null;
  const surveyorSurveyObj = surveys.find((s) => String(s.id) === String(surveyorSurveyId)) || null;

  // Build left-hand AI canvas overlays: crossings/blockages + ALL AI truck & people routes
  const aiMarkers = [];
  for (const r of aiSurvey?.routes || []) {
    for (const hit of r.crossings || []) {
      aiMarkers.push({ x: hit.x, y: hit.y, label: `Crossing #${hit.track_id}`, color: "#BE123C" });
    }
    for (const blk of r.blockages || []) {
      if (blk.x != null && blk.y != null) {
        aiMarkers.push({ x: blk.x, y: blk.y, label: `Blocked: ${blk.label}`, color: "#0F172A" });
      }
    }
  }

  const aiTruckRoutes = aiSurvey?.ai_truck_routes || [];
  const aiPeopleRoutes = aiSurvey?.ai_people_routes || [];
  const allAiOverlayRoutes = [
    ...aiTruckRoutes.map((r, idx) => ({
      points: r.points,
      route_type: "truck",
      primary: idx === 0,
      startLabel: idx === 0 ? `TRUCK START: ${r.start?.label || "Entry"}` : `T${idx + 1}`,
      endLabel: idx === 0 ? `TRUCK END: ${r.end?.label || "Exit"}` : undefined,
    })),
    ...aiPeopleRoutes.map((r, idx) => ({
      points: r.points,
      route_type: "pedestrian",
      primary: idx === 0,
      startLabel: idx === 0 ? `PEOPLE START: ${r.start?.label || "Entry"}` : `P${idx + 1}`,
      endLabel: idx === 0 ? `PEOPLE END: ${r.end?.label || "Safe"}` : undefined,
    })),
  ];

  // Right-hand Surveyor canvas stays completely blank except the survey image, the current draft, and optional surveyor-drawn routes
  const surveyorSavedRoutes = showSavedOnBlank ? routes.filter((r) => (r.source || "surveyor") === "surveyor") : [];
  const evaluatedRoutes = aiSurvey?.routes || [];

  function verdictTone(verdict) {
    if (verdict === "correct") return "green";
    if (verdict === "incorrect") return "rose";
    return "amber";
  }

  function approvalTone(status) {
    if (status === "approved") return "green";
    if (status === "rejected") return "rose";
    if (status === "needs_check") return "amber";
    return "slate";
  }

  return (
    <div>
      <PageHeader
        title="AI Suggested Survey vs Surveyor's Suggestions"
        subtitle="Left: AI automatically detects standing trucks & people and generates multiple Truck & People routes. Right: Blank map to draw your own routes, save, automatically re-compare, and verify/approve."
      />

      <form className="card mb-4 grid gap-3 p-4 md:grid-cols-5" onSubmit={uploadSurvey}>
        <div className="md:col-span-2">
          <label className="label">Upload aerial survey image</label>
          <input className="field" type="file" accept="image/*" onChange={(e) => setUploadFile(e.target.files?.[0] || null)} />
        </div>
        <div>
          <label className="label">Survey label</label>
          <input className="field" placeholder="e.g. Morning Flyover v2" value={uploadForm.label} onChange={(e) => setUploadForm({ ...uploadForm, label: e.target.value })} />
        </div>
        <div>
          <label className="label">Source / Drone</label>
          <input className="field" placeholder="e.g. Mavic 3E" value={uploadForm.source_name} onChange={(e) => setUploadForm({ ...uploadForm, source_name: e.target.value })} />
        </div>
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <label className="label">Capture date</label>
            <input className="field" type="date" value={uploadForm.capture_date} onChange={(e) => setUploadForm({ ...uploadForm, capture_date: e.target.value })} />
          </div>
          <button className="btn-primary shrink-0" type="submit">Add survey</button>
        </div>
      </form>

      {!surveys.length ? (
        <EmptyState title="No surveys recorded yet" body="Upload an aerial image above or set a video frame on Site Map to start." />
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            {/* LEFT PANE: AI Suggested Survey */}
            <section className="card flex flex-col p-4">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-sm font-bold text-navy-900">AI Suggested Survey</span>
                  <span className="ml-2"><Badge tone="green">Auto Truck &amp; People Routes</Badge></span>
                </div>
                <div className="flex flex-wrap gap-2">
                  <select className="field max-w-[165px]" value={aiSurveyId} onChange={(e) => setAiSurveyId(e.target.value)}>
                    {surveys.map((s) => (
                      <option key={s.id} value={s.id}>
                        v{s.version_num} · {s.label}
                      </option>
                    ))}
                  </select>
                  <select className="field max-w-[165px]" value={selectedVideoId} onChange={(e) => setSelectedVideoId(e.target.value)}>
                    <option value="">Auto (Video + Survey Image)</option>
                    <option value="image">Survey Image Only (YOLO)</option>
                    {videos.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.original_name} ({v.status})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {aiError && (
                <div className="mb-2 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                  <strong>AI Survey Error:</strong> {aiError}
                </div>
              )}

              <p className="mb-2 text-xs text-slate-500">
                Detected: <strong>{aiSurvey?.vehicle_track_count || 0}</strong> standing/tracked vehicle(s) ·{" "}
                <strong>{aiSurvey?.person_track_count || 0}</strong> person/people · Generated{" "}
                <strong>{aiTruckRoutes.length}</strong> truck route(s) &amp; <strong>{aiPeopleRoutes.length}</strong> people route(s)
              </p>

              <SiteCanvas
                imageUrl={aiSurveyObj?.image_url}
                siteMap={aiSurveyObj}
                zones={zones}
                routes={routes}
                pins={pins}
                tracks={aiSurvey?.tracks || []}
                trackDimensions={aiSurvey?.tracking_width ? { w: aiSurvey.tracking_width, h: aiSurvey.tracking_height } : null}
                markers={aiMarkers}
                imageDetections={aiSurvey?.image_detections || []}
                suggestedRoutes={allAiOverlayRoutes}
                showCorridor
                tool="pan"
              />

              <div className="mt-3 space-y-2.5 text-xs">
                <div className="rounded-xl border border-mint-400 bg-mint-100/60 p-3">
                  <div className="font-bold text-navy-900">AI Movement Summary</div>
                  <p className="mt-1 text-navy-900">{aiSurvey?.truck_guidance?.summary || "Computing routes…"}</p>
                  <p className="mt-1 text-slate-700">{aiSurvey?.truck_guidance?.free_summary}</p>
                </div>

                {aiTruckRoutes.length > 0 && (
                  <div>
                    <div className="mb-1 font-semibold text-emerald-800">
                      AI Truck Routes ({aiTruckRoutes.length} possible paths from standing truck / clear entry)
                    </div>
                    <div className="space-y-1.5">
                      {aiTruckRoutes.map((cand) => (
                        <div key={cand.candidate_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-emerald-50/70 px-3 py-2">
                          <div>
                            <div className="font-semibold text-navy-900">
                              {cand.route_name}: {cand.start?.label} → {cand.end?.label}
                            </div>
                            <div className="text-slate-600">
                              Distance: <strong>{cand.distance_display}</strong> · {cand.blockage_status}
                            </div>
                          </div>
                          <button type="button" className="btn-primary py-1 text-[11px]" disabled={comparing} onClick={() => adoptAiCandidate(cand)}>
                            Save &amp; Approve
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {aiPeopleRoutes.length > 0 && (
                  <div>
                    <div className="mb-1 font-semibold text-sky-800">
                      AI People Routes ({aiPeopleRoutes.length} safe pedestrian paths)
                    </div>
                    <div className="space-y-1.5">
                      {aiPeopleRoutes.map((cand) => (
                        <div key={cand.candidate_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-sky-50/80 px-3 py-2">
                          <div>
                            <div className="font-semibold text-navy-900">
                              {cand.route_name}: {cand.start?.label} → {cand.end?.label}
                            </div>
                            <div className="text-slate-600">
                              Distance: <strong>{cand.distance_display}</strong> · {cand.blockage_status}
                            </div>
                          </div>
                          <button type="button" className="btn-navy py-1 text-[11px]" disabled={comparing} onClick={() => adoptAiCandidate(cand)}>
                            Save &amp; Approve
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </section>

            {/* RIGHT PANE: Surveyor's Suggestions (Blank Drawing Canvas) */}
            <section className="card flex flex-col p-4">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-sm font-bold text-navy-900">Surveyor&apos;s Suggestions</span>
                  <span className="ml-2"><Badge tone="navy">Blank Drawing Canvas</Badge></span>
                </div>
                <div className="flex items-center gap-2">
                  <label className="flex items-center gap-1 text-xs text-slate-600">
                    <input type="checkbox" checked={showSavedOnBlank} onChange={(e) => setShowSavedOnBlank(e.target.checked)} />
                    Show my saved routes
                  </label>
                  <select className="field max-w-[175px]" value={surveyorSurveyId} onChange={(e) => setSurveyorSurveyId(e.target.value)}>
                    {surveys.map((s) => (
                      <option key={s.id} value={s.id}>
                        v{s.version_num} · {s.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <p className="mb-2 text-xs text-slate-500">
                Click points directly on this clean map to draw your route, then click <strong>Save Route &amp; Re-Compare</strong>.
              </p>

              <SiteCanvas
                imageUrl={surveyorSurveyObj?.image_url}
                siteMap={surveyorSurveyObj}
                zones={[]}
                pins={[]}
                tracks={[]}
                markers={[]}
                routes={surveyorSavedRoutes}
                draft={draft}
                showCorridor
                tool="draw"
                onImageClick={(pt) => setDraft((curr) => [...curr, pt])}
              />

              <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-navy-900">Draw &amp; save your route ({draft.length} point{draft.length === 1 ? "" : "s"})</span>
                  <div className="flex gap-2">
                    <button type="button" className="btn-ghost py-1 text-xs" disabled={!draft.length} onClick={() => setDraft((c) => c.slice(0, -1))}>
                      Undo point
                    </button>
                    <button type="button" className="btn-ghost py-1 text-xs" disabled={!draft.length} onClick={() => setDraft([])}>
                      Clear blank
                    </button>
                  </div>
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <input
                    className="field"
                    placeholder="Route name (e.g. Surveyor Route 1)"
                    value={routeName}
                    onChange={(e) => setRouteName(e.target.value)}
                  />
                  <select className="field" value={routeType} onChange={(e) => setRouteType(e.target.value)}>
                    <option value="truck">Truck / Vehicle Route</option>
                    <option value="pedestrian">People / Pedestrian Route</option>
                  </select>
                  <input
                    className="field"
                    placeholder="Start point (e.g. South Gate)"
                    value={entrance}
                    onChange={(e) => setEntrance(e.target.value)}
                  />
                  <input
                    className="field"
                    placeholder="Destination (e.g. Bay 1)"
                    value={destination}
                    onChange={(e) => setDestination(e.target.value)}
                  />
                </div>
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs text-slate-600">
                    <span>Width (px):</span>
                    <input className="field w-20 py-1 text-xs" type="number" min="6" value={width} onChange={(e) => setWidth(e.target.value)} />
                  </div>
                  <button
                    type="button"
                    className="btn-navy"
                    disabled={draft.length < 2 || comparing}
                    onClick={saveDrawnRouteAndRecompare}
                  >
                    {comparing ? "Saving & Re-comparing…" : "Save Route & Re-Compare"}
                  </button>
                </div>
              </div>
            </section>
          </div>

          {/* AUTOMATIC RE-COMPARISON, AI VERDICT & APPROVAL WORKFLOW */}
          <section className="card mt-4 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-semibold text-navy-900">
                  Route Re-Comparison, AI Verdict &amp; Supervisor Approval ({evaluatedRoutes.length} saved route{evaluatedRoutes.length === 1 ? "" : "s"})
                </h2>
                <p className="text-xs text-slate-500">
                  Every route you draw or adopt from AI is automatically re-compared against detections, zones, and blockages. Verify and approve or reject each route below.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <input
                  className="field w-48 py-1.5 text-xs"
                  placeholder="Verifier / Surveyor name"
                  value={approverName}
                  onChange={(e) => setApproverName(e.target.value)}
                />
                <button type="button" className="btn-ghost py-1.5 text-xs" onClick={() => load()}>
                  Re-compare now
                </button>
              </div>
            </div>

            {!evaluatedRoutes.length ? (
              <p className="text-sm text-slate-500">
                Draw a route on the blank Surveyor map on the right (or click <strong>Save &amp; Approve</strong> on an AI route on the left) to run re-comparison and approve routes.
              </p>
            ) : (
              <div className="space-y-3">
                {evaluatedRoutes.map((r) => (
                  <div key={r.route_id} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-bold text-navy-900">{r.route_name}</span>
                        <Badge tone={r.route_type === "truck" ? "navy" : "slate"}>
                          {r.route_type === "truck" ? "Truck Route" : "People Route"}
                        </Badge>
                        <Badge tone={r.source === "ai" ? "green" : "slate"}>
                          {r.source === "ai" ? "AI Adopted" : "Surveyor Drawn"}
                        </Badge>
                        {r.ai_verdict && (
                          <Badge tone={verdictTone(r.ai_verdict.verdict)}>{r.ai_verdict.label}</Badge>
                        )}
                        <Badge tone={approvalTone(r.approval_status)}>
                          Status: {titleCase(r.approval_status || "pending")}
                        </Badge>
                      </div>
                      <button type="button" className="text-xs text-rose-700 hover:underline" onClick={() => deleteRoute(r.route_id)}>
                        Delete
                      </button>
                    </div>

                    <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-700">
                      <span><strong>Path:</strong> {r.entrance || "—"} → {r.destination || "—"}</span>
                      <span><strong>Distance:</strong> {r.distance_display}</span>
                      <span><strong>Blockage:</strong> {r.blockage_status}</span>
                      <span><strong>Vehicle crossings:</strong> {r.observed_vehicle_crossings}</span>
                      <span><strong>Restricted zones:</strong> {r.restricted_zones_intersected}</span>
                    </div>

                    {r.ai_verdict?.reason && (
                      <p className="mt-1.5 rounded-lg bg-white px-2.5 py-1.5 text-xs text-slate-700">
                        <strong>AI Verdict:</strong> {r.ai_verdict.reason}
                      </p>
                    )}

                    {r.approved_by && (
                      <p className="mt-1 text-xs text-slate-600">
                        Verified by <strong>{r.approved_by}</strong>
                        {r.approved_at ? ` at ${r.approved_at}` : ""}
                        {r.approval_notes ? ` — "${r.approval_notes}"` : ""}
                      </p>
                    )}

                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                      <input
                        className="field flex-1 min-w-[180px] py-1 text-xs"
                        placeholder="Optional verification notes…"
                        value={approvalNotes[r.route_id] ?? r.approval_notes ?? ""}
                        onChange={(e) => setApprovalNotes((curr) => ({ ...curr, [r.route_id]: e.target.value }))}
                      />
                      <button
                        type="button"
                        className="btn-primary py-1 text-xs"
                        onClick={() => submitApproval(r.route_id, "approved")}
                      >
                        Verify &amp; Approve
                      </button>
                      <button
                        type="button"
                        className="btn-ghost py-1 text-xs"
                        onClick={() => submitApproval(r.route_id, "needs_check")}
                      >
                        Request Check
                      </button>
                      <button
                        type="button"
                        className="btn-danger py-1 text-xs"
                        onClick={() => submitApproval(r.route_id, "rejected")}
                      >
                        Reject / Incorrect
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      <section className="card mt-4 p-4">
        <h2 className="mb-2 font-semibold">Footage &amp; map version history</h2>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="table-wrap">
            <h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Drone footage</h3>
            <table className="data">
              <thead>
                <tr><th>File</th><th>Source</th><th>Captured</th><th>Uploaded</th></tr>
              </thead>
              <tbody>
                {videos.map((v) => (
                  <tr key={v.id}>
                    <td>{v.original_name}</td>
                    <td>{v.source || "—"}</td>
                    <td>{v.capture_date || "—"}</td>
                    <td className="text-xs">{v.created_at}</td>
                  </tr>
                ))}
                {!videos.length && <tr><td colSpan={4} className="text-slate-500">No footage uploaded.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="table-wrap">
            <h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Map versions</h3>
            <table className="data">
              <thead>
                <tr><th>Ver</th><th>Label</th><th>Source</th><th>Captured</th><th>Created</th></tr>
              </thead>
              <tbody>
                {surveys.map((s) => (
                  <tr key={s.id}>
                    <td>v{s.version_num}</td>
                    <td>{s.label}</td>
                    <td>{s.source_name || s.source_type}</td>
                    <td>{s.capture_date || "—"}</td>
                    <td className="text-xs">{s.created_at}</td>
                  </tr>
                ))}
                {!surveys.length && <tr><td colSpan={5} className="text-slate-500">No map surveys stored.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </div>
  );
}
