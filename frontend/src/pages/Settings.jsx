import { useEffect, useState } from "react";
import { api, apiJson } from "../services/api";
import { useApp } from "../context/AppState";
import { PageHeader } from "../components/ui";

const DEFAULT_CLASSES = ["person", "bicycle", "car", "motorcycle", "bus", "truck"];

export default function Settings() {
  const { toast } = useApp();
  const [settings, setSettings] = useState(null);
  const [users, setUsers] = useState([]);
  const [system, setSystem] = useState(null);
  const [availableClasses, setAvailableClasses] = useState(DEFAULT_CLASSES);
  const [customClass, setCustomClass] = useState("");
  const [user, setUser] = useState({ name: "", email: "", role: "supervisor" });

  async function load() {
    const data = await api("/api/settings");
    const classes = (data.settings.classes || "").split(",").map((c) => c.trim()).filter(Boolean);
    setSettings({ ...data.settings, classes });
    setUsers(data.users);
    try {
      const sys = await api("/api/system");
      setSystem(sys);
      if (sys?.class_names) {
        const modelClasses = Object.values(sys.class_names);
        const preferred = modelClasses.filter((name) =>
          ["person", "bicycle", "car", "motorcycle", "bus", "truck", "excavator", "bulldozer", "crane", "forklift", "dump_truck", "loader", "machinery"].includes(
            name.toLowerCase()
          )
        );
        const merged = Array.from(new Set([...(preferred.length ? preferred : modelClasses.slice(0, 20)), ...classes]));
        if (merged.length) setAvailableClasses(merged);
      }
    } catch (error) {
      setSystem({ ready: false, error: error.message });
    }
  }

  useEffect(() => {
    load().catch((error) => toast(error.message, "error"));
  }, [toast]);

  async function save(event) {
    event.preventDefault();
    try {
      const data = await apiJson("/api/settings", "PUT", settings);
      setSettings({ ...data.settings, classes: (data.settings.classes || "").split(",").filter(Boolean) });
      await load();
      toast("Settings saved. They apply to the next analysis job.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function addUser(event) {
    event.preventDefault();
    try {
      await apiJson("/api/users", "POST", user);
      setUser({ name: "", email: "", role: "supervisor" });
      await load();
      toast("User added.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function addCustomClass() {
    const trimmed = customClass.trim();
    if (!trimmed) return;
    setAvailableClasses((c) => Array.from(new Set([...c, trimmed])));
    setSettings((s) => ({ ...s, classes: Array.from(new Set([...(s.classes || []), trimmed])) }));
    setCustomClass("");
  }

  if (!settings) return <p className="text-sm text-slate-500">Loading settings…</p>;

  return (
    <div>
      <PageHeader
        title="Settings"
        subtitle="Detection settings apply to new analysis jobs. A missing model is reported; results are never simulated."
      />
      <form className="card grid gap-3 p-4 md:grid-cols-2" onSubmit={save}>
        <div>
          <label className="label">YOLO model path (.pt)</label>
          <input
            className="field"
            value={settings.model_path || ""}
            onChange={(e) => setSettings({ ...settings, model_path: e.target.value })}
          />
        </div>
        <div>
          <label className="label">Device</label>
          <select className="field" value={settings.device || "auto"} onChange={(e) => setSettings({ ...settings, device: e.target.value })}>
            <option value="auto">Auto</option>
            <option value="cpu">CPU</option>
            <option value="cuda:0">GPU cuda:0</option>
          </select>
        </div>
        <div>
          <label className="label">Confidence threshold</label>
          <input
            className="field"
            type="number"
            step="0.05"
            min="0.05"
            max="0.95"
            value={settings.confidence || 0.35}
            onChange={(e) => setSettings({ ...settings, confidence: e.target.value })}
          />
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="label">Frame stride</label>
            <input
              className="field"
              type="number"
              min="1"
              max="30"
              value={settings.frame_stride || 2}
              onChange={(e) => setSettings({ ...settings, frame_stride: e.target.value })}
            />
          </div>
          <div>
            <label className="label">Trail window (sec, 0 = full)</label>
            <input
              className="field"
              type="number"
              min="0"
              max="60"
              step="0.5"
              value={settings.trail_seconds ?? 2}
              onChange={(e) => setSettings({ ...settings, trail_seconds: e.target.value })}
            />
          </div>
        </div>
        <div className="md:col-span-2">
          <div className="label">Default detection classes</div>
          <div className="flex flex-wrap gap-3">
            {availableClasses.map((name) => (
              <label key={name} className="text-sm">
                <input
                  type="checkbox"
                  className="mr-1"
                  checked={(settings.classes || []).includes(name)}
                  onChange={(e) => {
                    const classes = new Set(settings.classes || []);
                    if (e.target.checked) classes.add(name);
                    else classes.delete(name);
                    setSettings({ ...settings, classes: [...classes] });
                  }}
                />
                {name}
              </label>
            ))}
          </div>
          <div className="mt-2 flex max-w-sm gap-2">
            <input
              className="field"
              placeholder="Custom class (e.g. excavator)"
              value={customClass}
              onChange={(e) => setCustomClass(e.target.value)}
            />
            <button type="button" className="btn-ghost shrink-0" onClick={addCustomClass}>
              Add class
            </button>
          </div>
        </div>
        <button className="btn-primary md:col-span-2" type="submit">
          Save settings
        </button>
      </form>
      <section className="card mt-4 p-4 text-sm">
        <h2 className="font-semibold">Model status</h2>
        {system?.ready ? (
          <p className="mt-2 text-mint-500 font-medium">
            Ready: {system.model_path}. Tracker: {system.tracker}. Suggested device: {system.device_suggestion}.
          </p>
        ) : (
          <p className="mt-2 text-rose-700">{system?.error || "Model not checked yet."}</p>
        )}
        <p className="mt-2 text-slate-600">{settings.construction_equipment_note || system?.construction_equipment_note}</p>
      </section>
      <section className="card mt-4 p-4">
        <h2 className="font-semibold">Supervisors &amp; Inspectors</h2>
        <form className="mt-3 grid gap-2 md:grid-cols-4" onSubmit={addUser}>
          <input className="field" placeholder="Name" value={user.name} onChange={(e) => setUser({ ...user, name: e.target.value })} required />
          <input className="field" placeholder="Email" value={user.email} onChange={(e) => setUser({ ...user, email: e.target.value })} />
          <select className="field" value={user.role} onChange={(e) => setUser({ ...user, role: e.target.value })}>
            <option>supervisor</option>
            <option>inspector</option>
          </select>
          <button className="btn-navy" type="submit">
            Add user
          </button>
        </form>
        <ul className="mt-3 space-y-1 text-sm">
          {users.map((item) => (
            <li key={item.id}>
              {item.name} · {item.role} · {item.email || "no email"}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
