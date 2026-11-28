import { useEffect, useState } from "react";
import { api, apiJson } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";

export default function Ground() {
  const { siteId, toast } = useApp();
  const [checks, setChecks] = useState([]);

  async function load() {
    const data = await api(`/api/ground-checks?site_id=${siteId}`);
    setChecks(data.checks);
  }

  useEffect(() => {
    if (siteId) load().catch((error) => toast(error.message, "error"));
  }, [siteId]);

  async function update(check, patch, file) {
    try {
      if (file) {
        const body = new FormData();
        Object.entries(patch).forEach(([key, value]) => body.append(key, value ?? ""));
        body.append("evidence", file);
        await api(`/api/ground-checks/${check.id}`, { method: "PUT", body });
      } else {
        await apiJson(`/api/ground-checks/${check.id}`, "PUT", patch);
      }
      await load();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="Ground Verification"
        subtitle="Physical checks such as gas levels and floor strength must be confirmed on site. Drone video cannot measure them."
      />
      {!checks.length ? (
        <EmptyState title="No ground checks" body="Assign checks from an inspection. Standard templates cover gas, floor strength and a route walk-down." />
      ) : (
        <div className="space-y-3">
          {checks.map((check) => (
            <article key={check.id} className="card p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="font-semibold">{check.description}</h2>
                  <p className="text-xs text-slate-500">{check.inspection_name} · {check.notes}</p>
                </div>
                <Badge tone={statusTone(check.status)}>{check.status}</Badge>
              </div>
              <div className="mt-3 grid gap-2 md:grid-cols-4">
                <input className="field" defaultValue={check.assignee || ""} placeholder="Assigned person" onBlur={(e) => update(check, { assignee: e.target.value })} />
                <select className="field" value={check.priority} onChange={(e) => update(check, { priority: e.target.value })}>
                  <option>low</option><option>medium</option><option>high</option>
                </select>
                <input className="field" type="date" defaultValue={check.due_date || ""} onBlur={(e) => update(check, { due_date: e.target.value })} />
                <select className="field" value={check.status} onChange={(e) => update(check, { status: e.target.value })}>
                  <option>pending</option><option>verified</option><option>failed</option><option>waived</option>
                </select>
              </div>
              <label className="btn-ghost mt-3 cursor-pointer">
                Attach evidence
                <input className="hidden" type="file" onChange={(e) => e.target.files?.[0] && update(check, { status: check.status }, e.target.files[0])} />
              </label>
              {check.evidence_url && <a className="ml-2 text-sm text-mint-500" href={check.evidence_url}>View evidence</a>}
              {check.status !== "pending" && (
                <button
                  type="button"
                  className="btn-ghost ml-2 mt-3"
                  onClick={() => apiJson(`/api/ground-checks/${check.id}/reopen`, "POST", {}).then(load)}
                >
                  Reopen check
                </button>
              )}
              {check.requires_physical ? <p className="mt-2 text-xs text-amber-800">Requires physical verification.</p> : null}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
