import { useEffect, useState } from "react";
import { api, apiJson, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, PageHeader, statusTone } from "../components/ui";

export default function Profile() {
  const { user, setUser, toast } = useApp();
  const [fullName, setFullName] = useState(user?.full_name || "");
  const [phone, setPhone] = useState(user?.phone || "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [assignedSites, setAssignedSites] = useState([]);

  useEffect(() => {
    setFullName(user?.full_name || "");
    setPhone(user?.phone || "");
    api("/api/auth/me")
      .then((data) => setAssignedSites(data.assigned_sites || []))
      .catch(() => {});
  }, [user]);

  async function save(event) {
    event.preventDefault();
    try {
      const data = await apiJson("/api/auth/profile", "PUT", {
        full_name: fullName,
        phone,
        current_password: currentPassword || undefined,
        new_password: newPassword || undefined,
      });
      setUser(data.user);
      setCurrentPassword("");
      setNewPassword("");
      toast("Profile updated.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <div>
      <PageHeader title="My Profile" subtitle="Manage your account details, password and assigned construction sites." />
      <div className="grid gap-4 lg:grid-cols-2">
        <form className="card space-y-3 p-4" onSubmit={save}>
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div>
              <div className="font-semibold text-navy-900">{user?.email}</div>
              <div className="text-xs text-slate-500">ID: {user?.worker_code}</div>
            </div>
            <Badge tone="navy">{titleCase(user?.role)}</Badge>
          </div>
          <div>
            <label className="label">Full name</label>
            <input className="field" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
          </div>
          <div>
            <label className="label">Phone number</label>
            <input className="field" value={phone} onChange={(e) => setPhone(e.target.value)} />
          </div>
          <div className="border-t border-slate-100 pt-3">
            <div className="label">Change password (optional)</div>
            <div className="grid gap-2 md:grid-cols-2">
              <input
                className="field"
                type="password"
                placeholder="Current password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
              <input
                className="field"
                type="password"
                placeholder="New password (min 8 chars)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
          </div>
          <button className="btn-primary" type="submit">
            Save profile
          </button>
        </form>

        <section className="card p-4">
          <h2 className="font-semibold">Assigned construction sites</h2>
          <ul className="mt-3 space-y-2 text-sm">
            {assignedSites.map((s) => (
              <li key={s.id} className="flex items-center justify-between rounded-xl bg-slate-50 px-3 py-2">
                <div>
                  <div className="font-medium">{s.name}</div>
                  <div className="text-xs text-slate-500">{s.location || "No location set"}</div>
                </div>
                <Badge tone={statusTone(s.entry_status === "open" ? "reviewed" : "hazard_flagged")}>
                  Entry: {s.entry_status}
                </Badge>
              </li>
            ))}
            {!assignedSites.length && <li className="text-slate-500">No sites assigned yet. Contact an admin or supervisor.</li>}
          </ul>
        </section>
      </div>
    </div>
  );
}
