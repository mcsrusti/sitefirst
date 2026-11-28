import { useEffect, useState } from "react";
import { UserPlus, ShieldCheck, Search, RefreshCw } from "lucide-react";
import { Badge, Modal, PageHeader, Spinner, statusTone } from "../components/ui";
import { api, apiJson, formatStamp, titleCase } from "../services/api";

const ROLES = [
  { value: "admin", label: "Admin" },
  { value: "supervisor", label: "Supervisor" },
  { value: "safety_officer", label: "Safety Officer" },
  { value: "worker", label: "Worker" },
  { value: "project_manager", label: "Project Manager" },
];

export default function AdminUsers() {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState({
    full_name: "",
    email: "",
    phone: "",
    password: "",
    role: "worker",
    account_status: "active",
  });

  const load = async () => {
    setLoading(true);
    setErr("");
    try {
      const qs = new URLSearchParams();
      if (roleFilter) qs.set("role", roleFilter);
      if (search.trim()) qs.set("q", search.trim());
      const res = await api(`/api/admin/users?${qs.toString()}`);
      setUsers(res.users || []);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [roleFilter]);

  const handleCreate = async (e) => {
    e.preventDefault();
    setErr("");
    setOk("");
    try {
      await apiJson("/api/admin/users", "POST", form);
      setOk(`Created user ${form.email}`);
      setShowCreate(false);
      setForm({ full_name: "", email: "", phone: "", password: "", role: "worker", account_status: "active" });
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!editing) return;
    setErr("");
    setOk("");
    try {
      const payload = {
        full_name: editing.full_name,
        email: editing.email,
        phone: editing.phone,
        role: editing.role,
        account_status: editing.account_status,
      };
      if (editing.new_password) payload.password = editing.new_password;
      await apiJson(`/api/admin/users/${editing.id}`, "PUT", payload);
      setOk(`Updated user ${editing.email}`);
      setEditing(null);
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  const toggleStatus = async (u) => {
    setErr("");
    setOk("");
    const next = u.account_status === "active" ? "inactive" : "active";
    try {
      await apiJson(`/api/admin/users/${u.id}`, "PUT", { account_status: next });
      setOk(`${u.email} is now ${next}`);
      await load();
    } catch (ex) {
      setErr(ex.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="User Management"
        subtitle="Create user accounts, assign SITEFIRST roles, edit profile details, and activate or deactivate access."
        actions={
          <div className="flex items-center gap-2">
            <button type="button" className="btn-ghost" onClick={load}>
              <RefreshCw className="w-4 h-4" /> Refresh
            </button>
            <button type="button" className="btn-primary" onClick={() => setShowCreate(true)}>
              <UserPlus className="w-4 h-4" /> Create user
            </button>
          </div>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}
      {ok && <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800">{ok}</div>}

      <div className="card p-4 mb-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            className="field pl-9"
            placeholder="Search by name, email, or phone..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && load()}
          />
        </div>
        <select className="field w-48" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
          <option value="">All roles</option>
          {ROLES.map((r) => (
            <option key={r.value} value={r.value}>{r.label}</option>
          ))}
        </select>
        <button type="button" className="btn-navy" onClick={load}>Filter</button>
      </div>

      <div className="card overflow-hidden">
        {loading ? (
          <div className="p-8 flex justify-center"><Spinner /></div>
        ) : (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Phone</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Last login</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td className="font-medium text-slate-900">{u.full_name}</td>
                    <td>{u.email}</td>
                    <td className="text-slate-500">{u.phone || "—"}</td>
                    <td>
                      <Badge tone={u.role === "admin" ? "navy" : "slate"}>{titleCase(u.role)}</Badge>
                    </td>
                    <td>
                      <Badge tone={statusTone(u.account_status)}>{titleCase(u.account_status)}</Badge>
                    </td>
                    <td className="text-slate-500">{formatStamp(u.last_login)}</td>
                    <td className="text-right space-x-2">
                      <button type="button" className="btn-ghost py-1 px-2.5 text-xs" onClick={() => setEditing({ ...u, new_password: "" })}>
                        Edit / Role
                      </button>
                      <button
                        type="button"
                        className={u.account_status === "active" ? "btn-danger py-1 px-2.5 text-xs" : "btn-primary py-1 px-2.5 text-xs"}
                        onClick={() => toggleStatus(u)}
                      >
                        {u.account_status === "active" ? "Deactivate" : "Activate"}
                      </button>
                    </td>
                  </tr>
                ))}
                {!users.length && (
                  <tr>
                    <td colSpan={7} className="text-center py-8 text-slate-500">No users matched the current filter.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showCreate && (
        <Modal title="Create User Account" onClose={() => setShowCreate(false)}>
          <form onSubmit={handleCreate} className="space-y-3">
            <div>
              <label className="label">Full name</label>
              <input className="field" required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
            </div>
            <div>
              <label className="label">Email</label>
              <input className="field" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            </div>
            <div>
              <label className="label">Phone number</label>
              <input className="field" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="label">Role</label>
                <select className="field" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                  {ROLES.map((r) => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Status</label>
                <select className="field" value={form.account_status} onChange={(e) => setForm({ ...form, account_status: e.target.value })}>
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">Temporary password (min 8 chars)</label>
              <input className="field" type="password" required minLength={8} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" className="btn-ghost" onClick={() => setShowCreate(false)}>Cancel</button>
              <button type="submit" className="btn-primary"><ShieldCheck className="w-4 h-4" /> Create account</button>
            </div>
          </form>
        </Modal>
      )}

      {editing && (
        <Modal title={`Edit User: ${editing.email}`} onClose={() => setEditing(null)}>
          <form onSubmit={handleSaveEdit} className="space-y-3">
            <div>
              <label className="label">Full name</label>
              <input className="field" required value={editing.full_name} onChange={(e) => setEditing({ ...editing, full_name: e.target.value })} />
            </div>
            <div>
              <label className="label">Email</label>
              <input className="field" type="email" required value={editing.email} onChange={(e) => setEditing({ ...editing, email: e.target.value })} />
            </div>
            <div>
              <label className="label">Phone</label>
              <input className="field" value={editing.phone || ""} onChange={(e) => setEditing({ ...editing, phone: e.target.value })} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="label">Role</label>
                <select className="field" value={editing.role} onChange={(e) => setEditing({ ...editing, role: e.target.value })}>
                  {ROLES.map((r) => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Account status</label>
                <select className="field" value={editing.account_status} onChange={(e) => setEditing({ ...editing, account_status: e.target.value })}>
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">Reset password (optional)</label>
              <input className="field" type="password" placeholder="Leave blank to keep current password" value={editing.new_password} onChange={(e) => setEditing({ ...editing, new_password: e.target.value })} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" className="btn-ghost" onClick={() => setEditing(null)}>Cancel</button>
              <button type="submit" className="btn-primary">Save changes</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
