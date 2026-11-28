import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiJson, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";

const EMPTY = {
  name: "",
  work_area: "",
  job_description: "",
  inspection_date: "",
  supervisor_name: "",
  entrance: "",
  destination: "",
  video_id: "",
  status: "draft",
};

export default function Inspections() {
  const { siteId, videos, toast } = useApp();
  const [items, setItems] = useState([]);
  const [form, setForm] = useState(EMPTY);
  const navigate = useNavigate();

  async function load() {
    const data = await api(`/api/inspections?site_id=${siteId}`);
    setItems(data.inspections);
  }

  useEffect(() => {
    if (siteId) load().catch((error) => toast(error.message, "error"));
  }, [siteId]);

  async function create(event) {
    event.preventDefault();
    try {
      const created = await apiJson("/api/inspections", "POST", {
        ...form,
        site_id: siteId,
        video_id: form.video_id ? Number(form.video_id) : null,
      });
      toast("Inspection created.", "success");
      navigate(`/inspections/${created.id}`);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function set(key, value) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  return (
    <div>
      <PageHeader title="Inspections" subtitle="Create a supervisor inspection linked to one site and one drone video." />
      <form className="card mb-4 grid gap-3 p-4 md:grid-cols-2" onSubmit={create}>
        {[
          ["name", "Inspection name"],
          ["work_area", "Work area"],
          ["inspection_date", "Inspection date"],
          ["supervisor_name", "Supervisor name"],
          ["entrance", "Starting entrance"],
          ["destination", "Destination"],
        ].map(([key, label]) => (
          <div key={key}>
            <label className="label">{label}</label>
            <input className="field" type={key === "inspection_date" ? "date" : "text"} value={form[key]} onChange={(e) => set(key, e.target.value)} required={key === "name"} />
          </div>
        ))}
        <div className="md:col-span-2">
          <label className="label">Job description</label>
          <textarea className="field" rows={3} value={form.job_description} onChange={(e) => set("job_description", e.target.value)} />
        </div>
        <div>
          <label className="label">Drone footage</label>
          <select className="field" value={form.video_id} onChange={(e) => set("video_id", e.target.value)}>
            <option value="">None</option>
            {videos.map((video) => <option key={video.id} value={video.id}>{video.original_name}</option>)}
          </select>
        </div>
        <div className="flex items-end">
          <button className="btn-primary" type="submit">Start New Inspection</button>
        </div>
      </form>
      {!items.length ? <EmptyState title="No inspections" body="Create one to record findings, ground checks and a supervisor decision." /> : (
        <div className="grid gap-3">
          {items.map((item) => (
            <button key={item.id} className="card flex items-center justify-between p-4 text-left" onClick={() => navigate(`/inspections/${item.id}`)}>
              <span>
                <span className="block font-semibold">{item.name}</span>
                <span className="text-xs text-slate-500">{item.inspection_date || item.created_at} · {item.supervisor_name || "Supervisor not set"}</span>
              </span>
              <Badge tone={statusTone(item.status)}>{titleCase(item.status)}</Badge>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
