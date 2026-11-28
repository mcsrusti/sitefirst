import { useState } from "react";
import { api, apiJson } from "../services/api";
import { useApp } from "../context/AppState";
import { EmptyState, PageHeader } from "../components/ui";

export default function Sites() {
  const { sites, refreshSites, toast, setSiteId } = useApp();
  const [form, setForm] = useState({ name: "", location: "", description: "" });
  const [editing, setEditing] = useState(null);

  async function create(event) {
    event.preventDefault();
    try {
      const site = await apiJson("/api/sites", "POST", form);
      setForm({ name: "", location: "", description: "" });
      await refreshSites();
      setSiteId(site.id);
      toast("Site registered.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function save(site) {
    try {
      await apiJson(`/api/sites/${site.id}`, "PUT", editing);
      setEditing(null);
      await refreshSites();
      toast("Site updated.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function remove(site) {
    if (!window.confirm(`Delete ${site.name}? Videos and inspections for this site will be removed.`)) return;
    try {
      await api(`/api/sites/${site.id}`, { method: "DELETE" });
      await refreshSites();
      toast("Site deleted.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <div>
      <PageHeader title="My Sites" subtitle="Each site keeps its own footage, map, zones and inspections." />
      <form className="card mb-4 grid gap-3 p-4 md:grid-cols-4" onSubmit={create}>
        <div>
          <label className="label">Site name</label>
          <input className="field" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
        </div>
        <div>
          <label className="label">Location</label>
          <input className="field" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} />
        </div>
        <div>
          <label className="label">Description</label>
          <input className="field" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        </div>
        <div className="flex items-end">
          <button className="btn-primary w-full" type="submit">
            Register site
          </button>
        </div>
      </form>
      {!sites.length ? (
        <EmptyState title="No sites yet" body="Register a construction or industrial site before uploading drone footage." />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {sites.map((site) => (
            <article key={site.id} className="card p-4">
              {editing?.id === site.id ? (
                <div className="space-y-2">
                  <input className="field" value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
                  <input className="field" value={editing.location || ""} onChange={(e) => setEditing({ ...editing, location: e.target.value })} />
                  <textarea className="field" rows={3} value={editing.description || ""} onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
                  <div className="flex gap-2">
                    <button className="btn-primary" onClick={() => save(site)}>Save</button>
                    <button className="btn-ghost" onClick={() => setEditing(null)}>Cancel</button>
                  </div>
                </div>
              ) : (
                <>
                  <h2 className="text-lg font-semibold">{site.name}</h2>
                  <p className="text-sm text-slate-500">{site.location || "Location not set"}</p>
                  <p className="mt-2 text-sm text-slate-600">{site.description}</p>
                  <p className="mt-3 text-xs text-slate-500">
                    {site.video_count} videos · {site.inspection_count} inspections
                  </p>
                  <div className="mt-3 flex gap-2">
                    <button className="btn-navy" onClick={() => setSiteId(site.id)}>Use this site</button>
                    <button className="btn-ghost" onClick={() => setEditing(site)}>Edit</button>
                    <button className="btn-danger" onClick={() => remove(site)}>Delete</button>
                  </div>
                </>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
