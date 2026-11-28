import { useEffect, useState } from "react";
import { Users, UserPlus, Trash2, ShieldAlert } from "lucide-react";
import { Badge, PageHeader, Spinner, titleCase } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api, apiJson } from "../services/api";

export default function TeamManagement() {
  const { user, sites, activeSiteId, setActiveSiteId, refresh } = useAppState();
  const [members, setMembers] = useState([]);
  const [directory, setDirectory] = useState([]);
  const [siteDetail, setSiteDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  const [addForm, setAddForm] = useState({ user_id: "", assigned_role: "worker", can_edit_decisions: false });
  const [entryForm, setEntryForm] = useState({
    entry_status: "open",
    restriction_reason: "",
    safety_announcements: "",
    allow_supervisor_override: false,
  });

  const canManage = user && ["admin", "supervisor"].includes(user.role);
  const canEditEntryStatus = user && ["admin", "supervisor", "safety_officer"].includes(user.role);

  const load = async () => {
    if (!activeSiteId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setErr("");
    try {
      const [mRes, uRes] = await Promise.all([
        api(`/api/sites/${activeSiteId}/members`),
        api("/api/team/users").catch(() => ({ users: [] })),
      ]);
      setMembers(mRes.members || []);
      setDirectory(uRes.users || []);
      const s = sites.find((x) => x.id === activeSiteId) || null;
      setSiteDetail(s);
      if (s) {
        setEntryForm({
          entry_status: s.entry_status || "open",
          restriction_reason: s.restriction_reason || "",
          safety_announcements: s.safety_announcements || "",
          allow_supervisor_override: Boolean(s.allow_supervisor_override),
        });
      }
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [activeSiteId, sites.length]);

  const handleAssign = async (e) => {
    e.preventDefault();
    if (!addForm.user_id) return;
    setErr("");
    setOk("");
    try {
      await apiJson(`/api/sites/${activeSiteId}/members`, "POST", {
        user_id: Number(addForm.user_id),
        assigned_role: addForm.assigned_role,
        can_edit_decisions: addForm.can_edit_decisions,
      });
      setOk("Member assigned to site team.");
      setAddForm({ user_id: "", assigned_role: "worker", can_edit_decisions: false });
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const handleRemove = async (userId) => {
    setErr("");
    setOk("");
    try {
      await api(`/api/sites/${activeSiteId}/members/${userId}`, { method: "DELETE" });
      setOk("Member removed from site.");
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const handleSaveEntryStatus = async (e) => {
    e.preventDefault();
    setErr("");
    setOk("");
    try {
      await apiJson(`/api/sites/${activeSiteId}/entry-status`, "PUT", entryForm);
      setOk("Site entry controls and safety announcements updated.");
      await refresh();
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="Site Teams & Access Control"
        subtitle="Assign authorized supervisors, safety officers, workers, and project managers per construction site."
        actions={
          <select className="field w-64" value={activeSiteId || ""} onChange={(e) => setActiveSiteId(Number(e.target.value))}>
            {sites.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}
      {ok && <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800">{ok}</div>}

      {loading ? (
        <div className="p-8 flex justify-center"><Spinner /></div>
      ) : !activeSiteId ? (
        <div className="card p-8 text-center text-slate-500">Select or create a construction site first.</div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="lg:col-span-2 space-y-5">
            {canManage && (
              <form onSubmit={handleAssign} className="card p-5 space-y-3">
                <div className="font-semibold text-slate-900 flex items-center gap-2">
                  <UserPlus className="w-4 h-4 text-mint-700" /> Assign team member to {siteDetail?.name}
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <select
                    className="field md:col-span-2"
                    value={addForm.user_id}
                    onChange={(e) => {
                      const uid = e.target.value;
                      const picked = directory.find((u) => String(u.id) === uid);
                      setAddForm({ ...addForm, user_id: uid, assigned_role: picked?.role || "worker" });
                    }}
                    required
                  >
                    <option value="">Select registered user...</option>
                    {directory.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.full_name} ({u.email}) — {titleCase(u.role)}
                      </option>
                    ))}
                  </select>
                  <select
                    className="field"
                    value={addForm.assigned_role}
                    onChange={(e) => setAddForm({ ...addForm, assigned_role: e.target.value })}
                  >
                    <option value="supervisor">Supervisor</option>
                    <option value="safety_officer">Safety Officer</option>
                    <option value="worker">Worker</option>
                    <option value="project_manager">Project Manager</option>
                  </select>
                </div>
                {addForm.assigned_role === "project_manager" && (
                  <label className="flex items-center gap-2 text-xs text-slate-600">
                    <input
                      type="checkbox"
                      checked={addForm.can_edit_decisions}
                      onChange={(e) => setAddForm({ ...addForm, can_edit_decisions: e.target.checked })}
                    />
                    Grant decision edit permission (default Project Manager access is read-only)
                  </label>
                )}
                <button type="submit" className="btn-primary">Assign to site</button>
              </form>
            )}

            <div className="card overflow-hidden">
              <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
                <span className="font-semibold text-slate-900 flex items-center gap-2">
                  <Users className="w-4 h-4 text-navy-700" /> Assigned Team Members ({members.length})
                </span>
              </div>
              <table className="data">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Account Role</th>
                    <th>Site Role</th>
                    <th className="text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {members.map((m) => (
                    <tr key={m.id}>
                      <td className="font-medium text-slate-900">{m.full_name}</td>
                      <td>{m.email}</td>
                      <td><Badge tone="slate">{titleCase(m.account_role)}</Badge></td>
                      <td>
                        <Badge tone="navy">{titleCase(m.assigned_role)}</Badge>
                        {m.can_edit_decisions ? <span className="ml-1.5 text-[11px] text-emerald-700 font-medium">+Edit</span> : null}
                      </td>
                      <td className="text-right">
                        {canManage && (
                          <button type="button" className="btn-danger py-1 px-2 text-xs" onClick={() => handleRemove(m.user_id)}>
                            <Trash2 className="w-3.5 h-3.5" /> Remove
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {!members.length && (
                    <tr>
                      <td colSpan={5} className="text-center py-6 text-slate-500">No members assigned yet.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <form onSubmit={handleSaveEntryStatus} className="card p-5 space-y-4 h-fit">
            <div className="font-semibold text-slate-900 flex items-center gap-2">
              <ShieldAlert className="w-4 h-4 text-amber-600" /> Site Entry Gate & Announcements
            </div>
            <div>
              <label className="label">Site entry status</label>
              <select
                className="field"
                disabled={!canEditEntryStatus}
                value={entryForm.entry_status}
                onChange={(e) => setEntryForm({ ...entryForm, entry_status: e.target.value })}
              >
                <option value="open">Open — QR Entry Allowed</option>
                <option value="restricted">Restricted — QR Entry Blocked</option>
                <option value="closed">Closed — Site Closed</option>
              </select>
            </div>
            <div>
              <label className="label">Restriction / closure reason</label>
              <textarea
                className="field"
                rows={2}
                disabled={!canEditEntryStatus}
                placeholder="e.g., Heavy crane lift in Sector B until 15:00"
                value={entryForm.restriction_reason}
                onChange={(e) => setEntryForm({ ...entryForm, restriction_reason: e.target.value })}
              />
            </div>
            <div>
              <label className="label">Worker safety announcement</label>
              <textarea
                className="field"
                rows={3}
                disabled={!canEditEntryStatus}
                placeholder="Visible on worker dashboard and QR scan confirmations."
                value={entryForm.safety_announcements}
                onChange={(e) => setEntryForm({ ...entryForm, safety_announcements: e.target.value })}
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                disabled={!canEditEntryStatus}
                checked={entryForm.allow_supervisor_override}
                onChange={(e) => setEntryForm({ ...entryForm, allow_supervisor_override: e.target.checked })}
              />
              Allow Supervisor manual entry override when site is restricted
            </label>
            {canEditEntryStatus && (
              <button type="submit" className="btn-navy w-full justify-center">Update site controls</button>
            )}
          </form>
        </div>
      )}
    </div>
  );
}
