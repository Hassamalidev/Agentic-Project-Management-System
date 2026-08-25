import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { ApiError } from "@/lib/api";
import { Button, Field, Notice } from "@/components/ui";

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email, password);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(from ?? "/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, null, "Something went wrong."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <form className="card auth-card" onSubmit={onSubmit}>
        <div className="auth-brand">
          <span className="brand-mark" aria-hidden>PM</span>
          <span>Project Manager</span>
        </div>
        <div>
          <h1>Sign in</h1>
          <p className="muted" style={{ margin: "0.15rem 0 0" }}>
            Delivery, planning and access control for software teams.
          </p>
        </div>

        {error && (
          <Notice kind="error" title={errorTitle(error)}>
            {error.message}
            {error.code === "account_locked" && (
              <p className="muted">
                Repeated failed sign-ins temporarily lock an account. This is automatic
                and clears on its own.
              </p>
            )}
          </Notice>
        )}

        <Field
          label="Email"
          name="email"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Field
          label="Password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />

        <Button type="submit" loading={busy}>
          Sign in
        </Button>

        <div className="auth-links">
          <Link to="/forgot-password">Forgot your password?</Link>
          <Link to="/register">Create an organization</Link>
        </div>
      </form>
    </div>
  );
}

function errorTitle(error: ApiError): string {
  switch (error.code) {
    case "account_locked":
      return "Account temporarily locked";
    case "invite_pending":
      return "Invitation not accepted";
    case "account_inactive":
      return "Account inactive";
    default:
      return "Could not sign in";
  }
}
