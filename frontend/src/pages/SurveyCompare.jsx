import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiJson, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";
import SiteCanvas from "../components/SiteCanvas";

const CHANGE_TYPES = [
  ["new_obstruction", "New obstruction"],
  ["moved_equipment", "Moved equipment"],
  ["blocked_entrance", "Blocked entrance"],
  ["ground_disturbance", "Ground disturbance"],
  ["other", "Other change"],
];

export default function SurveyCompare() {
  const { siteId, videos, toast } = useApp();
  const [surveys, setSurveys] = useState([]);
  const [changes, setChanges] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [inspections, setInspections] = useState([]);
  const [olderId, setOlderId] = useState("");
  const [newerId, setNewerId] = useState("");
  const [pinningSide, setPinningSide] = useState("newer");
  const [pinForm, setPinForm] = useState({
    change_type: "new_obstruction",
    title: "",
    description: "",
    route_id: "",
    inspection_id: "",
    created_by: "",
    x: null,
    y: null,
  });
  const [uploadForm, setUploadForm] = useState({ label: "", source_name: "", capture_date: "" });
  const [uploadFile, setUploadFile] = useState(null);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    if (!siteId) return;
    const [surveyData, changeData, routeData, inspData] = await Promise.all([
      api(`/api/sites/${siteId}/surveys`),
      api(`/api/sites/${siteId}/survey-changes`),
      api(`/api/sites/${siteId}/routes`),
      api(`/api/inspections?site_id=${siteId}`),
    ]);
    const list = surveyData.surveys || [];
    setSurveys(list);
    setChanges(changeData.changes || []);
    setRoutes(routeData.routes || []);
    setInspections(inspData.inspections || []);
    if (list.length >= 2) {
      setNewerId((curr) => (curr && list.some((s) => String(s.id) === String(curr)) ? curr : String(list[0].id)));
      setOlderId((curr) => (curr && list.some((s) => String(s.id) === String(curr)) ? curr : String(list[1].id)));
    } else if (list.length === 1) {
      setNewerId(String(list[0].id));
      setOlderId(String(list[0].id));
    }
  }, [siteId]);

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
      toast("New aerial survey added to site history.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function saveChange(confirmReopen = false) {
    if (pinForm.x == null || pinForm.y == null) return toast("Click on a survey image to pin the change location.", "error");
    if (!pinForm.title.trim()) return toast("Enter a short title for the change.", "error");
    try {
      const res = await apiJson(`/api/sites/${siteId}/survey-changes`, "POST", {
        older_survey_id: Number(olderId),
        newer_survey_id: Number(newerId),
        change_type: pinForm.change_type,
        title: pinForm.title,
        description: pinForm.description,
        route_id: pinForm.route_id ? Number(pinForm.route_id) : null,
        inspection_id: pinForm.inspection_id ? Number(pinForm.inspection_id) : null,
        created_by: pinForm.created_by,
        side: pinningSide,
        x: pinForm.x,
        y: pinForm.y,
        confirm_reopen: confirmReopen,
      });
      setPinForm((c) => ({ ...c, title: "", description: "", x: null, y: null }));
      await load();
      if (confirmReopen) {
        toast(`Change confirmed. Reopened ${res.reopened_inspections?.length || 0} inspection(s) for review.`, "success");
      } else {
        toast("Site change pinned.", "success");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function confirmReopen(change) {
    try {
      const res = await apiJson(`/api/survey-changes/${change.id}/confirm-reopen`, "POST", {
        route_id: change.route_id || null,
        inspection_id: change.inspection_id || null,
      });
      await load();
      toast(
        `Confirmed change and reopened ${res.reopened_inspections?.length || 0} inspection(s) (${res.reopened_checks || 0} checks). Earlier decisions preserved.`,
        "success"
      );
    } catch (err) {
      toast(err.message, "error");
    }
  }

  const older = surveys.find((s) => String(s.id) === String(olderId)) || null;
  const newer = surveys.find((s) => String(s.id) === String(newerId)) || null;

  const olderMarkers = changes
    .filter((c) => String(c.older_survey_id) === String(olderId))
    .map((c) => ({ x: c.x, y: c.y, label: c.title, color: c.status === "reopened_review" ? "#B91C1C" : "#D97706" }));
  const newerMarkers = changes
    .filter((c) => String(c.newer_survey_id) === String(newerId))
    .map((c) => ({ x: c.x, y: c.y, label: c.title, color: c.status === "reopened_review" ? "#B91C1C" : "#D97706" }));
  if (pinForm.x != null && pinForm.y != null && pinningSide === "older") {
    olderMarkers.push({ x: pinForm.x, y: pinForm.y, label: "New pin", color: "#1F8A70" });
  }
  if (pinForm.x != null && pinForm.y != null && pinningSide === "newer") {
    newerMarkers.push({ x: pinForm.x, y: pinForm.y, label: "New pin", color: "#1F8A70" });
  }

  return (
    <div>
      <PageHeader
        title="Survey Compare & History"
        subtitle="Compare previous and newer aerial views side by side, pin site changes, and reopen affected route inspections while keeping earlier decisions in the timeline."
      />

      <form className="card mb-4 grid gap-3 p-4 md:grid-cols-5" onSubmit={uploadSurvey}>
        <div className="md:col-span-2">
          <label className="label">Upload new aerial survey image</label>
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
        <EmptyState title="No surveys recorded yet" body="Upload an aerial image above or set a video frame on Site Map to start building survey history." />
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            <section className="card p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-semibold text-navy-900">Previous survey</span>
                <select className="field max-w-xs" value={olderId} onChange={(e) => setOlderId(e.target.value)}>
                  {surveys.map((s) => (
                    <option key={s.id} value={s.id}>
                      v{s.version_num} · {s.label} ({s.capture_date || s.created_at.slice(0, 10)})
                    </option>
                  ))}
                </select>
              </div>
              {older && (
                <p className="mb-2 text-xs text-slate-500">
                  Source: {older.source_name || older.source_type} · Captured: {older.capture_date || "unknown"} · Uploaded: {older.created_at}
                </p>
              )}
              <SiteCanvas
                imageUrl={older?.image_url}
                siteMap={older}
                routes={routes}
                markers={olderMarkers}
                tool="draw"
                onImageClick={(pt) => {
                  setPinningSide("older");
                  setPinForm((c) => ({ ...c, x: pt[0], y: pt[1] }));
                }}
              />
            </section>
            <section className="card p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-semibold text-navy-900">Newer survey</span>
                <select className="field max-w-xs" value={newerId} onChange={(e) => setNewerId(e.target.value)}>
                  {surveys.map((s) => (
                    <option key={s.id} value={s.id}>
                      v{s.version_num} · {s.label} ({s.capture_date || s.created_at.slice(0, 10)})
                    </option>
                  ))}
                </select>
              </div>
              {newer && (
                <p className="mb-2 text-xs text-slate-500">
                  Source: {newer.source_name || newer.source_type} · Captured: {newer.capture_date || "unknown"} · Uploaded: {newer.created_at}
                </p>
              )}
              <SiteCanvas
                imageUrl={newer?.image_url}
                siteMap={newer}
                routes={routes}
                markers={newerMarkers}
                tool="draw"
                onImageClick={(pt) => {
                  setPinningSide("newer");
                  setPinForm((c) => ({ ...c, x: pt[0], y: pt[1] }));
                }}
              />
            </section>
          </div>

          <section className="card mt-4 p-4">
            <h2 className="font-semibold">Pin a site change</h2>
            <p className="mt-1 text-xs text-slate-500">
              Click either aerial view above to set the change coordinates, select any affected route or inspection, and save or confirm &amp; reopen review.
            </p>
            <div className="mt-3 grid gap-3 md:grid-cols-4">
              <select className="field" value={pinForm.change_type} onChange={(e) => setPinForm({ ...pinForm, change_type: e.target.value })}>
                {CHANGE_TYPES.map(([val, lbl]) => (
                  <option key={val} value={val}>{lbl}</option>
                ))}
              </select>
              <input
                className="field"
                placeholder="Change title (e.g. Pallet stack on North path)"
                value={pinForm.title}
                onChange={(e) => setPinForm({ ...pinForm, title: e.target.value })}
              />
              <select className="field" value={pinForm.route_id} onChange={(e) => setPinForm({ ...pinForm, route_id: e.target.value })}>
                <option value="">Affected route (optional)</option>
                {routes.map((r) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </select>
              <select className="field" value={pinForm.inspection_id} onChange={(e) => setPinForm({ ...pinForm, inspection_id: e.target.value })}>
                <option value="">Affected inspection (optional)</option>
                {inspections.map((i) => (
                  <option key={i.id} value={i.id}>{i.name} ({titleCase(i.status)})</option>
                ))}
              </select>
              <input
                className="field md:col-span-2"
                placeholder="Description / details"
                value={pinForm.description}
                onChange={(e) => setPinForm({ ...pinForm, description: e.target.value })}
              />
              <input
                className="field"
                placeholder="Supervisor name"
                value={pinForm.created_by}
                onChange={(e) => setPinForm({ ...pinForm, created_by: e.target.value })}
              />
              <div className="flex items-center text-xs text-slate-600">
                {pinForm.x != null ? `Pinned (${pinForm.x.toFixed(0)}, ${pinForm.y.toFixed(0)}) on ${pinningSide}` : "Click an aerial view to pin location"}
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <button className="btn-primary" type="button" onClick={() => saveChange(false)}>Pin change</button>
              <button className="btn-navy" type="button" onClick={() => saveChange(true)}>Confirm change &amp; reopen route review</button>
            </div>
          </section>

          {changes.length > 0 && (
            <section className="card mt-4 p-4">
              <h2 className="mb-2 font-semibold">Pinned site changes</h2>
              <div className="table-wrap">
                <table className="data">
                  <thead>
                    <tr>
                      <th>Change</th>
                      <th>Surveys</th>
                      <th>Affected route / inspection</th>
                      <th>Status</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {changes.map((c) => (
                      <tr key={c.id}>
                        <td>
                          <div className="font-medium">{c.title}</div>
                          <div className="text-xs text-slate-500">{titleCase(c.change_type)} · {c.description || "—"}</div>
                        </td>
                        <td className="text-xs">{c.older_label} → {c.newer_label}</td>
                        <td className="text-xs">
                          {c.route_name || "No route"} ·{" "}
                          {c.inspection_id ? (
                            <button className="text-mint-500 hover:underline" onClick={() => navigate(`/inspections/${c.inspection_id}`)}>
                              {c.inspection_name || `Inspection #${c.inspection_id}`}
                            </button>
                          ) : (
                            "Site-wide"
                          )}
                        </td>
                        <td><Badge tone={statusTone(c.status === "reopened_review" ? "needs_ground_verification" : c.status)}>{titleCase(c.status)}</Badge></td>
                        <td className="space-x-2">
                          {c.status === "open" && (
                            <button className="btn-navy py-1 text-xs" onClick={() => confirmReopen(c)}>
                              Confirm &amp; reopen check
                            </button>
                          )}
                          <button
                            className="btn-ghost py-1 text-xs text-rose-700"
                            onClick={() => api(`/api/survey-changes/${c.id}`, { method: "DELETE" }).then(load)}
                          >
                            Delete
                          </button>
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
