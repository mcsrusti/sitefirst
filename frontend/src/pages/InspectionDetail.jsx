import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, apiJson, downloadBlob, formatStamp, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, PageHeader, statusTone } from "../components/ui";

const ACTION_TYPES = [
  ["clear_entrance", "Clear entrance"],
  ["review_crossing", "Review crossing"],
  ["change_walkway", "Change walkway"],
  ["other", "Other corrective action"],
];

export default function InspectionDetail() {
  const { id } = useParams();
  const { toast, site, setVideoId } = useApp();
  const [inspection, setInspection] = useState(null);
  const [routes, setRoutes] = useState([]);
  const [accessPoints, setAccessPoints] = useState([]);
  const [finding, setFinding] = useState({ description: "", timestamp: "" });
  const [photo, setPhoto] = useState(null);
  const [check, setCheck] = useState({ description: "", assignee: "", priority: "medium", due_date: "", notes: "" });
  const [newAction, setNewAction] = useState({ action_type: "clear_entrance", description: "", assignee: "", route_id: "", due_date: "" });
  const [verifyDrafts, setVerifyDrafts] = useState({});
  const [decision, setDecision] = useState({
    decision: "hold",
    reason: "",
    supervisor_name: "",
    route_id: "",
    entrance: "",
    follow_ups: "",
    acknowledged: false,
  });
  const navigate = useNavigate();

  const load = useCallback(async () => {
    const data = await api(`/api/inspections/${id}`);
    setInspection(data);
    const [routeData, apData] = await Promise.all([
      api(`/api/sites/${data.site_id}/routes`),
      api(`/api/sites/${data.site_id}/access-points`).catch(() => ({ access_points: [] })),
    ]);
    setRoutes(routeData.routes);
    setAccessPoints(apData.access_points || []);
    setDecision((current) => ({
      ...current,
      supervisor_name: data.supervisor_name || current.supervisor_name,
      entrance: data.entrance || current.entrance,
    }));
  }, [id]);

  useEffect(() => {
    load().catch((error) => toast(error.message, "error"));
  }, [load, toast]);

  async function addFinding(event) {
    event.preventDefault();
    const body = new FormData();
    body.append("description", finding.description);
    if (finding.timestamp) body.append("timestamp", finding.timestamp);
    if (photo) body.append("photo", photo);
    try {
      await api(`/api/inspections/${id}/findings`, { method: "POST", body });
      setFinding({ description: "", timestamp: "" });
      setPhoto(null);
      await load();
      toast("Finding added.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function addCheck(event) {
    event.preventDefault();
    try {
      await apiJson(`/api/inspections/${id}/ground-checks`, "POST", { ...check, requires_physical: true });
      setCheck({ description: "", assignee: "", priority: "medium", due_date: "", notes: "" });
      await load();
      toast("Ground check assigned.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function assignAction(event) {
    event.preventDefault();
    try {
      await apiJson(`/api/inspections/${id}/actions`, "POST", {
        ...newAction,
        route_id: newAction.route_id ? Number(newAction.route_id) : null,
      });
      setNewAction({ action_type: "clear_entrance", description: "", assignee: "", route_id: "", due_date: "" });
      await load();
      toast("Corrective action assigned.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function verifyAndCloseAction(actionId) {
    const draft = verifyDrafts[actionId] || {};
    const body = new FormData();
    body.append("status", "done");
    body.append("verifier_name", draft.verifier_name || "");
    if (draft.verification_notes) body.append("verification_notes", draft.verification_notes);
    if (draft.file) body.append("evidence", draft.file);
    try {
      await api(`/api/actions/${actionId}`, { method: "PUT", body });
      setVerifyDrafts((curr) => {
        const next = { ...curr };
        delete next[actionId];
        return next;
      });
      await load();
      toast("Action verified and closed with evidence.", "success");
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

  async function saveDecision(event) {
    event.preventDefault();
    try {
      await apiJson(`/api/inspections/${id}/decision`, "POST", {
        ...decision,
        route_id: decision.route_id ? Number(decision.route_id) : null,
        follow_ups: decision.follow_ups
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean),
      });
      await load();
      toast("Decision recorded with route, footage and map version snapshot.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function handleDownload(path, fallback) {
    try {
      await downloadBlob(path, fallback);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  if (!inspection) return <p className="text-sm text-slate-500">Loading inspection…</p>;

  const openHazards = (inspection.hazards || []).filter((h) => h.status === "open");
  const latestComparison = inspection.comparisons?.[0]?.results || null;
  const decisions = inspection.decisions || (inspection.decision ? [inspection.decision] : []);
  const reopenedChanges = (inspection.survey_changes || []).filter((c) => c.status === "reopened_review");
  const verifiedChecks = (inspection.checks || []).filter((c) => c.status === "verified");
  const pendingChecks = (inspection.checks || []).filter((c) => c.status === "pending");
  const failedChecks = (inspection.checks || []).filter((c) => c.status === "failed");
  const openActions = (inspection.actions || []).filter((a) => a.status === "open");
  const doneActions = (inspection.actions || []).filter((a) => a.status === "done");

  return (
    <div>
      <PageHeader
        title={inspection.name}
        subtitle={`${site?.name || "Site"} · ${inspection.work_area || "Work area not set"} · ${inspection.job_description || ""}`}
        actions={
          <div className="flex flex-wrap gap-2">
            {inspection.video_id && (
              <button
                className="btn-ghost"
                onClick={() => {
                  setVideoId(inspection.video_id);
                  navigate(`/analysis?video=${inspection.video_id}`);
                }}
              >
                Open drone footage
              </button>
            )}
            <button
              className="btn-ghost"
              onClick={() => handleDownload(`/api/reports/inspections/${id}/handover.pdf`, `sitefirst-handover-${id}.pdf`)}
            >
              Shift handover PDF
            </button>
            <button
              className="btn-primary"
              onClick={() => handleDownload(`/api/reports/inspections/${id}/pdf`, `sitefirst-inspection-${id}.pdf`)}
            >
              Inspection PDF
            </button>
          </div>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Badge tone={statusTone(inspection.status)}>{titleCase(inspection.status)}</Badge>
        <span className="text-sm text-slate-500">
          Entrance {inspection.entrance || "—"} → {inspection.destination || "—"}
        </span>
      </div>

      {reopenedChanges.length > 0 && (
        <div className="mb-4 rounded-2xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <strong>Reopened after site change:</strong> {reopenedChanges.map((c) => c.title).join("; ")}. Earlier decisions are preserved below; complete the pending checks and record a new review.
        </div>
      )}

      {inspection.hazards?.length > 0 && (
        <section className="card mb-4 p-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="font-semibold">Potential conflicts &amp; zone events ({openHazards.length} open)</h2>
            <span className="text-xs text-slate-500">Open items must be confirmed or dismissed before choosing &ldquo;Approve entry after required checks&rdquo;.</span>
          </div>
          <div className="table-wrap max-h-60 overflow-auto">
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
                {inspection.hazards.map((h) => (
                  <tr key={h.id}>
                    <td>{titleCase(h.event_type)}</td>
                    <td>#{h.track_id ?? "—"} {h.class_name || ""}</td>
                    <td>{formatStamp(h.timestamp)}</td>
                    <td><Badge tone={statusTone(h.status)}>{h.status}</Badge></td>
                    <td className="space-x-2">
                      {h.video_id && (
                        <button
                          className="btn-ghost"
                          onClick={() => navigate(`/analysis?video=${h.video_id}&t=${h.timestamp || 0}&track=${h.track_id || ""}`)}
                        >
                          View evidence
                        </button>
                      )}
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

      {latestComparison?.routes?.length > 0 && (
        <section className="card mb-4 overflow-x-auto p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">Linked route comparison</h2>
            {latestComparison.recommendation && (
              <div className="flex items-center gap-2">
                <Badge tone="green">Suggested: {latestComparison.recommendation.recommended_route_name}</Badge>
                <button
                  type="button"
                  className="btn-ghost py-1 text-xs"
                  onClick={() =>
                    setDecision((c) => ({
                      ...c,
                      route_id: String(latestComparison.recommendation.recommended_route_id),
                      entrance: latestComparison.recommendation.entrance || c.entrance,
                    }))
                  }
                >
                  Use suggested route
                </button>
              </div>
            )}
          </div>
          <table className="data">
            <thead>
              <tr>
                <th>Route</th>
                <th>Distance</th>
                <th>Blockage</th>
                <th>Vehicle crossings</th>
                <th>Machinery overlap (s)</th>
                <th>Restricted zones</th>
                <th>Unverified portions</th>
                <th>Recommendation</th>
              </tr>
            </thead>
            <tbody>
              {latestComparison.routes.map((r) => (
                <tr key={r.route_id}>
                  <td>
                    {r.route_name}{" "}
                    {latestComparison.recommendation?.recommended_route_id === r.route_id && <Badge tone="green">Suggested</Badge>}
                  </td>
                  <td>{r.distance_display || (r.route_length_px != null ? `${r.route_length_px} px` : "—")}</td>
                  <td>
                    <Badge tone={r.blockage_count ? "rose" : "green"}>{r.blockage_status || "Clear"}</Badge>
                  </td>
                  <td>{r.observed_vehicle_crossings}</td>
                  <td>{r.warning_area_overlap_seconds}</td>
                  <td>{r.restricted_zones_intersected}</td>
                  <td>{r.unverified_portions ?? r.sections_requiring_verification?.length ?? 0}</td>
                  <td>
                    {r.ai_recommendation ? (
                      <Badge
                        tone={
                          r.ai_recommendation.status === "avoid"
                            ? "rose"
                            : r.ai_recommendation.status === "verify_before_approval"
                              ? "amber"
                              : "green"
                        }
                      >
                        {r.ai_recommendation.label}
                      </Badge>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <form className="card space-y-2 p-4" onSubmit={addFinding}>
          <h2 className="font-semibold">Findings and evidence</h2>
          <textarea
            className="field"
            rows={3}
            placeholder="Description"
            value={finding.description}
            onChange={(e) => setFinding({ ...finding, description: e.target.value })}
            required
          />
          <input
            className="field"
            type="number"
            step="0.1"
            placeholder="Video timestamp (seconds)"
            value={finding.timestamp}
            onChange={(e) => setFinding({ ...finding, timestamp: e.target.value })}
          />
          <input className="field" type="file" accept="image/*" onChange={(e) => setPhoto(e.target.files?.[0] || null)} />
          <button className="btn-primary" type="submit">
            Add finding
          </button>
          <ul className="space-y-2 text-sm">
            {inspection.findings.map((item) => (
              <li key={item.id} className="rounded-xl bg-slate-50 p-2">
                <div>{item.description}</div>
                <div className="mt-1 flex items-center justify-between text-xs text-slate-500">
                  <span>{item.timestamp != null ? formatStamp(item.timestamp) : "No timestamp"}</span>
                  {item.timestamp != null && inspection.video_id && (
                    <button
                      type="button"
                      className="text-mint-500 hover:underline"
                      onClick={() => navigate(`/analysis?video=${inspection.video_id}&t=${item.timestamp}`)}
                    >
                      Seek in video
                    </button>
                  )}
                </div>
                {item.photo_url && <img alt="Finding" src={item.photo_url} className="mt-2 max-h-40 rounded-lg" />}
              </li>
            ))}
          </ul>
        </form>

        <form className="card space-y-2 p-4" onSubmit={addCheck}>
          <h2 className="font-semibold">Ground checks</h2>
          <p className="text-xs text-amber-800">
            Gas levels and floor strength are not detected from ordinary drone video. Assign them as physical checks.
          </p>
          <textarea
            className="field"
            rows={2}
            placeholder="Check description"
            value={check.description}
            onChange={(e) => setCheck({ ...check, description: e.target.value })}
            required
          />
          <input
            className="field"
            placeholder="Assigned person"
            value={check.assignee}
            onChange={(e) => setCheck({ ...check, assignee: e.target.value })}
          />
          <div className="grid grid-cols-2 gap-2">
            <select className="field" value={check.priority} onChange={(e) => setCheck({ ...check, priority: e.target.value })}>
              <option>low</option>
              <option>medium</option>
              <option>high</option>
            </select>
            <input className="field" type="date" value={check.due_date} onChange={(e) => setCheck({ ...check, due_date: e.target.value })} />
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" type="submit">
              Assign check
            </button>
            <button
              className="btn-ghost"
              type="button"
              onClick={() => api(`/api/inspections/${id}/ground-checks/standard`, { method: "POST" }).then(load)}
            >
              Add standard physical checks
            </button>
          </div>
          <ul className="space-y-2 text-sm">
            {inspection.checks.map((item) => (
              <li key={item.id} className="rounded-xl bg-slate-50 p-2">
                <div className="flex justify-between gap-2">
                  <span>{item.description}</span>
                  <select
                    className="rounded-lg border border-slate-200 bg-white px-2 py-0.5 text-xs"
                    value={item.status}
                    onChange={(e) => apiJson(`/api/ground-checks/${item.id}`, "PUT", { status: e.target.value }).then(load)}
                  >
                    <option value="pending">pending</option>
                    <option value="verified">verified</option>
                    <option value="failed">failed</option>
                    <option value="waived">waived</option>
                  </select>
                </div>
                <div className="mt-1 flex items-center justify-between text-xs text-slate-500">
                  <span>{item.assignee || "Unassigned"} · {item.priority} · due {item.due_date || "—"}</span>
                  {item.status !== "pending" && (
                    <button
                      type="button"
                      className="text-amber-700 hover:underline"
                      onClick={() => apiJson(`/api/ground-checks/${item.id}/reopen`, "POST", {}).then(load)}
                    >
                      Reopen check
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </form>
      </div>

      <section className="card mt-4 p-4">
        <h2 className="font-semibold">Assign &amp; verify fixes (corrective actions)</h2>
        <p className="mt-1 text-xs text-slate-500">
          Assign a person to clear an entrance, review a crossing, or change a walkway. Closing an action requires later verification evidence and the verifier&apos;s name.
        </p>
        <form className="mt-3 grid gap-2 md:grid-cols-5" onSubmit={assignAction}>
          <select
            className="field"
            value={newAction.action_type}
            onChange={(e) => setNewAction({ ...newAction, action_type: e.target.value })}
          >
            {ACTION_TYPES.map(([val, lbl]) => (
              <option key={val} value={val}>{lbl}</option>
            ))}
          </select>
          <input
            className="field md:col-span-2"
            placeholder="Action description (e.g. Clear pallets from North Gate)"
            value={newAction.description}
            onChange={(e) => setNewAction({ ...newAction, description: e.target.value })}
            required
          />
          <input
            className="field"
            placeholder="Assigned owner"
            value={newAction.assignee}
            onChange={(e) => setNewAction({ ...newAction, assignee: e.target.value })}
          />
          <div className="flex gap-2">
            <select
              className="field"
              value={newAction.route_id}
              onChange={(e) => setNewAction({ ...newAction, route_id: e.target.value })}
            >
              <option value="">Route (optional)</option>
              {routes.map((r) => (
                <option key={r.id} value={r.id}>{r.name}</option>
              ))}
            </select>
            <button className="btn-primary shrink-0" type="submit">Assign</button>
          </div>
        </form>

        <div className="mt-3 space-y-2">
          {(inspection.actions || []).map((action) => {
            const draft = verifyDrafts[action.id] || {};
            return (
              <div key={action.id} className="rounded-xl bg-slate-50 p-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-medium">{action.description}</span>{" "}
                    <span className="text-xs text-slate-500">
                      · {titleCase(action.action_type || "other")} · Owner: {action.assignee || "Unassigned"}
                      {action.route_name ? ` · Route: ${action.route_name}` : ""}
                    </span>
                  </div>
                  <Badge tone={statusTone(action.status)}>{action.status}</Badge>
                </div>
                {action.status === "done" ? (
                  <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-600">
                    <span>Verified by <strong>{action.verifier_name}</strong> at {action.verified_at}</span>
                    {action.verification_notes && <span>Notes: {action.verification_notes}</span>}
                    {action.evidence_url && (
                      <a className="text-mint-500 hover:underline" href={action.evidence_url} target="_blank" rel="noreferrer">
                        View verification evidence
                      </a>
                    )}
                  </div>
                ) : (
                  <div className="mt-2 grid gap-2 md:grid-cols-4">
                    <input
                      className="field"
                      placeholder="Verifier name (required to close)"
                      value={draft.verifier_name || ""}
                      onChange={(e) =>
                        setVerifyDrafts((c) => ({ ...c, [action.id]: { ...draft, verifier_name: e.target.value } }))
                      }
                    />
                    <input
                      className="field"
                      placeholder="Verification notes"
                      value={draft.verification_notes || ""}
                      onChange={(e) =>
                        setVerifyDrafts((c) => ({ ...c, [action.id]: { ...draft, verification_notes: e.target.value } }))
                      }
                    />
                    <input
                      className="field"
                      type="file"
                      accept="image/*,.pdf"
                      onChange={(e) =>
                        setVerifyDrafts((c) => ({ ...c, [action.id]: { ...draft, file: e.target.files?.[0] || null } }))
                      }
                    />
                    <button type="button" className="btn-navy" onClick={() => verifyAndCloseAction(action.id)}>
                      Verify &amp; close action
                    </button>
                  </div>
                )}
              </div>
            );
          })}
          {!(inspection.actions || []).length && <p className="text-sm text-slate-500">No corrective actions assigned yet.</p>}
        </div>
      </section>

      <form className="card mt-4 space-y-3 p-4" onSubmit={saveDecision}>
        <div>
          <h2 className="font-semibold">Pre-entry approval</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            After completing the inspection, review the job summary below and record the supervisor decision.
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Job summary</div>
          <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg bg-white p-2.5">
              <div className="text-slate-500">Work area &amp; path</div>
              <div className="mt-0.5 font-semibold text-navy-900">{inspection.work_area || "Not set"}</div>
              <div className="text-slate-600">{inspection.entrance || "—"} → {inspection.destination || "—"}</div>
            </div>
            <div className="rounded-lg bg-white p-2.5">
              <div className="text-slate-500">AI Route Suggestion</div>
              {latestComparison?.recommendation ? (
                <>
                  <div className="mt-0.5 font-semibold text-navy-900">
                    {latestComparison.recommendation.recommended_route_name} ({latestComparison.recommendation.distance_display || "—"})
                  </div>
                  <div className={latestComparison.recommendation.blockage_count ? "text-rose-700" : "text-mint-500"}>
                    {latestComparison.recommendation.blockage_status || "Clear"} · {latestComparison.recommendation.recommended_action || "Verify before approval"}
                  </div>
                </>
              ) : (
                <div className="mt-0.5 text-slate-500">No linked route comparison yet</div>
              )}
            </div>
            <div className="rounded-lg bg-white p-2.5">
              <div className="text-slate-500">Hazards &amp; findings</div>
              <div className="mt-0.5 font-semibold text-navy-900">
                {openHazards.length} open hazard(s) · {(inspection.findings || []).length} finding(s)
              </div>
              <div className="text-slate-600">
                {openHazards.length ? "Resolve open hazards before approving entry" : "No open hazards blocking approval"}
              </div>
            </div>
            <div className="rounded-lg bg-white p-2.5">
              <div className="text-slate-500">Checks &amp; corrective actions</div>
              <div className="mt-0.5 font-semibold text-navy-900">
                Checks: {verifiedChecks.length} verified / {pendingChecks.length} pending
                {failedChecks.length ? ` / ${failedChecks.length} failed` : ""}
              </div>
              <div className="text-slate-600">
                Actions: {doneActions.length} closed / {openActions.length} open
              </div>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          AI analysis is decision support only. Final site entry approval requires supervisor verification. Do not treat a detection as an automatic approval.
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          {[
            ["hold", "Hold entry"],
            ["ground_verification", "Request further inspection"],
            ["proceed", "Approve entry after required checks"],
          ].map(([value, label]) => (
            <label
              key={value}
              className={`cursor-pointer rounded-xl border p-3 text-sm ${
                decision.decision === value ? "border-mint-500 bg-mint-100" : "border-slate-200"
              }`}
            >
              <input
                type="radio"
                name="decision"
                className="mr-2"
                checked={decision.decision === value}
                onChange={() => setDecision({ ...decision, decision: value })}
              />
              {label}
            </label>
          ))}
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          <input
            className="field"
            placeholder="Supervisor name"
            value={decision.supervisor_name}
            onChange={(e) => setDecision({ ...decision, supervisor_name: e.target.value })}
            required
          />
          <input
            className="field"
            placeholder="Selected entrance / exit"
            value={decision.entrance}
            onChange={(e) => setDecision({ ...decision, entrance: e.target.value })}
          />
          <select className="field" value={decision.route_id} onChange={(e) => setDecision({ ...decision, route_id: e.target.value })}>
            <option value="">Preferred route</option>
            {routes.map((route) => (
              <option key={route.id} value={route.id}>
                {route.name}
              </option>
            ))}
          </select>
        </div>
        {accessPoints.length > 0 && (
          <div className="rounded-xl bg-slate-50 p-3 text-xs">
            <div className="mb-1.5 font-semibold text-navy-900">Marked access points (entrances &amp; exits) — select clear alternative if one is blocked:</div>
            <div className="flex flex-wrap gap-2">
              {accessPoints.map((ap) => (
                <button
                  key={ap.id}
                  type="button"
                  onClick={() => setDecision({ ...decision, entrance: ap.label })}
                  className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1 transition ${
                    decision.entrance === ap.label
                      ? "border-mint-500 bg-mint-100"
                      : ap.blocked
                        ? "border-rose-200 bg-rose-50"
                        : "border-slate-200 bg-white hover:border-mint-500"
                  }`}
                >
                  <span className="font-medium">{ap.label}</span>
                  <Badge tone={ap.blocked ? "rose" : "green"}>{ap.blocked ? "Blocked" : "Clear"}</Badge>
                </button>
              ))}
            </div>
          </div>
        )}
        <textarea
          className="field"
          rows={3}
          placeholder="Decision reason (at least 10 characters)"
          value={decision.reason}
          onChange={(e) => setDecision({ ...decision, reason: e.target.value })}
          required
        />
        <textarea
          className="field"
          rows={2}
          placeholder="Optional follow-up actions, one per line"
          value={decision.follow_ups}
          onChange={(e) => setDecision({ ...decision, follow_ups: e.target.value })}
        />
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={decision.acknowledged}
            onChange={(e) => setDecision({ ...decision, acknowledged: e.target.checked })}
          />
          I confirm this decision is a supervisor review and is not an automatic AI approval.
        </label>
        <div className="flex flex-wrap gap-2">
          <button className="btn-navy" type="submit">
            Save decision
          </button>
          <button className="btn-ghost" type="button" onClick={() => navigate("/reports")}>
            Open pre-job briefing &amp; handover
          </button>
        </div>

        {decisions.length > 0 && (
          <div className="mt-3 space-y-2">
            <div className="label">Decision history (with route, footage &amp; map version)</div>
            {decisions.map((dec) => (
              <div key={dec.id} className="rounded-xl bg-slate-50 p-3 text-sm text-slate-700">
                <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                  <span>
                    {titleCase(dec.decision)} · {dec.supervisor_name}
                  </span>
                  <span className="text-xs font-normal text-slate-500">{dec.created_at}</span>
                </div>
                <div className="mt-1">{dec.reason}</div>
                <div className="mt-1 flex flex-wrap gap-3 text-xs text-slate-500">
                  <span>Entrance: {dec.entrance || "—"}</span>
                  <span>Route: {dec.route_name || dec.route_id || "—"}</span>
                  <span>
                    Footage: {dec.video_name || "—"}
                    {dec.video_source ? ` (${dec.video_source})` : ""}
                    {dec.video_capture_date ? ` · captured ${dec.video_capture_date}` : ""}
                  </span>
                  <span>Map version: {dec.map_version_label || (dec.survey_version ? `v${dec.survey_version}` : "—")}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </form>
    </div>
  );
}
