import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { ApiError } from "@/lib/api";
import { Button, Field, Notice } from "@/components/ui";

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({
    organization_name: "",
    full_name: "",
    email: "",
    password: "",
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await register(form);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, null, "Something went wrong."));
    } finally {
      setBusy(false);
    }
  }

  const fieldErrors = error?.fieldErrors ?? {};

  return (
    <div className="auth-shell">
      <form className="card auth-card" onSubmit={onSubmit}>
        <div className="auth-brand">
          <span className="brand-mark" aria-hidden>PM</span>
          <span>Project Manager</span>
        </div>
        <div>
          <h1>Create your organization</h1>
          <p className="muted" style={{ margin: "0.15rem 0 0" }}>
            You will be its first Admin. Everyone else joins by invitation.
          </p>
        </div>

        {error && Object.keys(fieldErrors).length === 0 && (
          <Notice kind="error" title="Could not create the organization">
            {error.message}
          </Notice>
        )}

        <Field
          label="Organization name"
          name="organization_name"
          required
          value={form.organization_name}
          onChange={set("organization_name")}
          error={fieldErrors.organization_name?.[0]}
          placeholder="Acme Software House"
        />
        <Field
          label="Your name"
          name="full_name"
          required
          value={form.full_name}
          onChange={set("full_name")}
          error={fieldErrors.full_name?.[0]}
        />
        <Field
          label="Work email"
          name="email"
          type="email"
          autoComplete="username"
          required
          value={form.email}
          onChange={set("email")}
          error={fieldErrors.email?.[0]}
        />
        <Field
          label="Password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          value={form.password}
          onChange={set("password")}
          error={fieldErrors.password?.[0]}
          hint="At least 12 characters. Length matters more than symbols."
        />

        <Button type="submit" loading={busy}>
          Create organization
        </Button>

        <div className="auth-links">
          <Link to="/login">Already have an account? Sign in</Link>
        </div>
      </form>
    </div>
  );
}
