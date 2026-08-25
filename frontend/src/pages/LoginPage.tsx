import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { ApiError } from "@/lib/api";
import { Button, Field, Notice } from "@/components/ui";
import { Icon } from "@/components/Icon";
import { DemoCredentials } from "@/components/DemoCredentials";

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(withEmail: string, withPassword: string) {
    setError(null);
    setBusy(true);
    try {
      await login(withEmail, withPassword);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(from ?? "/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, null, "Something went wrong."));
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void submit(email, password);
  }

  return (
    <div className="split-shell">
      {/* The left panel is decorative but not empty: it says what the product is
          for, which is the one thing a sign-in page can usefully do with the
          space it has. Hidden on narrow screens rather than stacked. */}
      <aside className="split-aside">
        <div className="split-aside-inner">
          <div className="auth-brand">
            <span className="brand-mark" aria-hidden>
              PM
            </span>
            <span>Project Manager</span>
          </div>

          <p className="split-lede">
            Delivery, planning and access control for software teams.
          </p>

          <ul className="split-points">
            <li>
              <Icon name="board" size={16} />
              <div>
                <strong>Boards that respect roles</strong>
                <span>
                  A developer reads the whole board and moves only their own cards. Enforced
                  server-side, not hidden in the interface.
                </span>
              </div>
            </li>
            <li>
              <Icon name="epic" size={16} />
              <div>
                <strong>Epics and sprints, independently</strong>
                <span>
                  An epic can span four sprints; a sprint can pull from three epics.
                </span>
              </div>
            </li>
            <li>
              <Icon name="shield" size={16} />
              <div>
                <strong>Isolation you can verify</strong>
                <span>
                  Tenant separation at the application and the database, with an audit trail
                  from day one.
                </span>
              </div>
            </li>
          </ul>
        </div>
      </aside>

      <main className="split-main">
        <form className="auth-card" onSubmit={onSubmit}>
          <div className="auth-brand compact">
            <span className="brand-mark" aria-hidden>
              PM
            </span>
            <span>Project Manager</span>
          </div>

          <div>
            <h1>Sign in</h1>
            <p className="muted" style={{ margin: "0.2rem 0 0" }}>
              Welcome back.
            </p>
          </div>

          {/* Offered above the form, because someone evaluating this wants a way
              in before they want a password field. */}
          <DemoCredentials
            busy={busy}
            onUse={(demoEmail, demoPassword) => {
              setEmail(demoEmail);
              setPassword(demoPassword);
              void submit(demoEmail, demoPassword);
            }}
          />

          {error && (
            <Notice kind="error" title={errorTitle(error)}>
              {error.message}
              {error.code === "account_locked" && (
                <p className="muted">
                  Repeated failed sign-ins lock an account for a short cooling-off period.
                  This is automatic and clears on its own.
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
      </main>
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
