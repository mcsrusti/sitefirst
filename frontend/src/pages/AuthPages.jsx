import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Activity, ShieldCheck } from "lucide-react";
import { apiJson } from "../services/api";
import { useApp } from "../context/AppState";

function AuthShell({ title, subtitle, children }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-navy-950 px-4 py-10">
      <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
        <div className="mb-5 flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-mint-500 text-white">
            <Activity size={20} />
          </span>
          <div>
            <div className="text-lg font-bold tracking-wide text-navy-900">SITEFIRST</div>
            <div className="text-xs text-slate-500">Drone-Based Pre-Entry Inspection &amp; Route Planning</div>
          </div>
        </div>
        <h1 className="text-xl font-bold text-navy-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-600">{subtitle}</p>}
        <div className="mt-5">{children}</div>
      </div>
    </div>
  );
}

export function LoginPage() {
  const { login, needsAdminSetup, toast } = useApp();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await login(email, password);
      toast("Signed in.", "success");
      navigate("/");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Sign in" subtitle="Access your role-based SITEFIRST safety and site entry dashboard.">
      {needsAdminSetup && (
        <div className="mb-4 rounded-xl border border-mint-400 bg-mint-100/70 p-3 text-xs text-navy-900">
          <div className="flex items-center gap-1.5 font-semibold">
            <ShieldCheck size={15} /> First-time setup required
          </div>
          <p className="mt-1">No administrator account exists yet.</p>
          <Link to="/setup-admin" className="mt-1.5 inline-block font-semibold text-mint-500 underline">
            Create initial Administrator account →
          </Link>
        </div>
      )}
      <form className="space-y-3" onSubmit={submit}>
        <div>
          <label className="label">Email address</label>
          <input className="field" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </div>
        <div>
          <label className="label">Password</label>
          <input className="field" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </div>
        <button className="btn-primary w-full" disabled={busy} type="submit">
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
      <div className="mt-4 flex items-center justify-between text-xs text-slate-600">
        <Link className="text-mint-500 hover:underline" to="/forgot-password">
          Forgot password?
        </Link>
        <Link className="font-semibold text-navy-900 hover:underline" to="/register">
          Register as Worker
        </Link>
      </div>
    </AuthShell>
  );
}

export function RegisterPage() {
  const { register, toast } = useApp();
  const [form, setForm] = useState({
    full_name: "",
    email: "",
    phone: "",
    password: "",
    confirm_password: "",
  });
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await register(form);
      toast("Account created.", "success");
      navigate("/");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Worker Registration"
      subtitle="New self-registered accounts start with the Worker role. Privileged roles are assigned only by an administrator."
    >
      <form className="space-y-3" onSubmit={submit}>
        <div>
          <label className="label">Full name</label>
          <input className="field" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required />
        </div>
        <div>
          <label className="label">Email address</label>
          <input className="field" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
        </div>
        <div>
          <label className="label">Phone number</label>
          <input className="field" type="tel" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
        </div>
        <div>
          <label className="label">Password (min 8 chars)</label>
          <input className="field" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
        </div>
        <div>
          <label className="label">Confirm password</label>
          <input className="field" type="password" value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} required />
        </div>
        <button className="btn-primary w-full" disabled={busy} type="submit">
          {busy ? "Creating account…" : "Create account"}
        </button>
      </form>
      <p className="mt-4 text-center text-xs text-slate-600">
        Already have an account?{" "}
        <Link className="font-semibold text-mint-500 hover:underline" to="/login">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}

export function SetupAdminPage() {
  const { setupAdmin, toast } = useApp();
  const [form, setForm] = useState({
    full_name: "",
    email: "",
    phone: "",
    password: "",
    confirm_password: "",
  });
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await setupAdmin(form);
      toast("Administrator account created.", "success");
      navigate("/");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Initial Administrator Setup"
      subtitle="Creates the first ADMIN account. This setup automatically locks once an admin exists."
    >
      <form className="space-y-3" onSubmit={submit}>
        <div>
          <label className="label">Full name</label>
          <input className="field" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required />
        </div>
        <div>
          <label className="label">Admin email</label>
          <input className="field" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
        </div>
        <div>
          <label className="label">Phone</label>
          <input className="field" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
        </div>
        <div>
          <label className="label">Password (min 8 chars)</label>
          <input className="field" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
        </div>
        <div>
          <label className="label">Confirm password</label>
          <input className="field" type="password" value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} required />
        </div>
        <button className="btn-navy w-full" disabled={busy} type="submit">
          {busy ? "Creating admin…" : "Create Administrator"}
        </button>
      </form>
      <p className="mt-4 text-center text-xs">
        <Link className="text-mint-500 hover:underline" to="/login">
          Back to sign in
        </Link>
      </p>
    </AuthShell>
  );
}

export function ForgotPasswordPage() {
  const { toast } = useApp();
  const [email, setEmail] = useState("");
  const [result, setResult] = useState(null);

  async function submit(event) {
    event.preventDefault();
    try {
      const data = await apiJson("/api/auth/forgot-password", "POST", { email });
      setResult(data);
      toast("Reset request processed.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <AuthShell title="Forgot Password" subtitle="Enter your account email to request a password reset token.">
      <form className="space-y-3" onSubmit={submit}>
        <div>
          <label className="label">Email address</label>
          <input className="field" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </div>
        <button className="btn-primary w-full" type="submit">
          Request password reset
        </button>
      </form>
      {result && (
        <div className="mt-4 rounded-xl bg-slate-50 p-3 text-xs text-slate-700">
          <p>{result.message}</p>
          {result.reset_token && (
            <div className="mt-2">
              <div className="font-semibold">Local reset link:</div>
              <Link className="break-all text-mint-500 underline" to={`/reset-password?token=${encodeURIComponent(result.reset_token)}`}>
                Reset password now →
              </Link>
            </div>
          )}
        </div>
      )}
      <p className="mt-4 text-center text-xs">
        <Link className="text-mint-500 hover:underline" to="/login">
          Back to sign in
        </Link>
      </p>
    </AuthShell>
  );
}

export function ResetPasswordPage() {
  const { toast } = useApp();
  const [searchParams] = useSearchParams();
  const [token, setToken] = useState(() => searchParams.get("token") || "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    try {
      await apiJson("/api/auth/reset-password", "POST", {
        token,
        password,
        confirm_password: confirm,
      });
      toast("Password updated. Please sign in.", "success");
      navigate("/login");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  return (
    <AuthShell title="Reset Password" subtitle="Enter your reset token and choose a new password.">
      <form className="space-y-3" onSubmit={submit}>
        <div>
          <label className="label">Reset token</label>
          <input className="field" value={token} onChange={(e) => setToken(e.target.value)} required />
        </div>
        <div>
          <label className="label">New password (min 8 chars)</label>
          <input className="field" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </div>
        <div>
          <label className="label">Confirm password</label>
          <input className="field" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
        </div>
        <button className="btn-primary w-full" type="submit">
          Update password
        </button>
      </form>
      <p className="mt-4 text-center text-xs">
        <Link className="text-mint-500 hover:underline" to="/login">
          Back to sign in
        </Link>
      </p>
    </AuthShell>
  );
}
