/**
 * The four pages reached from a link in an email: verify address, request a
 * reset, complete a reset, and accept an invitation.
 */

import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { ApiError, api } from "@/lib/api";
import { Button, Field, Notice, Spinner } from "@/components/ui";

export function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const [state, setState] = useState<"working" | "done" | "failed">("working");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!token) {
      setState("failed");
      setMessage("This link is missing its token.");
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        await api.post<{ message: string }>(
          "/auth/verify-email",
          { token },
          { skipAuthRetry: true },
        );
        if (!cancelled) {
          setState("done");
          setMessage("Your email address is confirmed.");
        }
      } catch (err) {
        if (cancelled) return;
        setState("failed");
        setMessage(err instanceof ApiError ? err.message : "Verification failed.");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);

  return (
    <div className="auth-shell">
      <div className="card auth-card">
        <h1>Email verification</h1>
        {state === "working" && <Spinner />}
        {state === "done" && <Notice kind="success">{message}</Notice>}
        {state === "failed" && (
          <Notice kind="error" title="Could not verify">
            {message} You can request a fresh link from your account settings.
          </Notice>
        )}
        <div className="auth-links">
          <Link to="/">Continue</Link>
        </div>
      </div>
    </div>
  );
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.post("/auth/forgot-password", { email }, { skipAuthRetry: true });
    } finally {
      // The endpoint answers 202 whether or not the address exists, so the UI
      // must not branch on the result either. Branching here would reintroduce
      // the account enumeration the backend deliberately avoids.
      setSent(true);
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <form className="card auth-card" onSubmit={onSubmit}>
        <h1>Reset your password</h1>
        {sent ? (
          <Notice kind="success" title="Check your inbox">
            If an account exists for {email}, a reset link is on its way. It expires in 30
            minutes and can be used once.
          </Notice>
        ) : (
          <>
            <p className="muted">We will email you a link to choose a new password.</p>
            <Field
              label="Email"
              name="email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <Button type="submit" loading={busy}>
              Send reset link
            </Button>
          </>
        )}
        <div className="auth-links">
          <Link to="/login">Back to sign in</Link>
        </div>
      </form>
    </div>
  );
}

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setFieldError(undefined);
    if (password !== confirm) {
      setFieldError("The two passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/auth/reset-password", { token, password }, { skipAuthRetry: true });
      setDone(true);
      setTimeout(() => navigate("/login", { replace: true }), 2000);
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldError(err.fieldErrors.password?.[0]);
        if (!err.fieldErrors.password) setError(err.message);
      } else {
        setError("Something went wrong.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <form className="card auth-card" onSubmit={onSubmit}>
        <h1>Choose a new password</h1>
        {done ? (
          <Notice kind="success" title="Password updated">
            All existing sessions were signed out. Redirecting you to sign in.
          </Notice>
        ) : (
          <>
            {error && <Notice kind="error">{error}</Notice>}
            {!token && <Notice kind="error">This link is missing its token.</Notice>}
            <Field
              label="New password"
              name="password"
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              error={fieldError}
              hint="At least 12 characters."
            />
            <Field
              label="Confirm new password"
              name="confirm"
              type="password"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
            <Button type="submit" loading={busy} disabled={!token}>
              Update password
            </Button>
          </>
        )}
      </form>
    </div>
  );
}

export function AcceptInvitePage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { acceptInvite } = useAuth();
  const token = params.get("token") ?? "";
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setFieldError(undefined);
    setBusy(true);
    try {
      await acceptInvite(token, password, fullName || undefined);
      navigate("/", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldError(err.fieldErrors.password?.[0]);
        if (!err.fieldErrors.password) setError(err.message);
      } else {
        setError("Something went wrong.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <form className="card auth-card" onSubmit={onSubmit}>
        <h1>Accept your invitation</h1>
        <p className="muted">Set a password to activate your account.</p>
        {error && <Notice kind="error">{error}</Notice>}
        {!token && <Notice kind="error">This link is missing its token.</Notice>}
        <Field
          label="Your name"
          name="full_name"
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          hint="Leave blank to keep the name your administrator entered."
        />
        <Field
          label="Choose a password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={fieldError}
          hint="At least 12 characters."
        />
        <Button type="submit" loading={busy} disabled={!token}>
          Activate account
        </Button>
      </form>
    </div>
  );
}
