/**
 * Account settings.
 *
 * Closes a real gap: the API has had `PATCH /users/me` and
 * `POST /auth/change-password` since Phase 1, but there was no way to reach
 * either from the interface — you could be locked into a password you were
 * given in an invitation email and never change it.
 *
 * Changing a password ends every session, including this one. That is the
 * backend's deliberate behaviour (a password change is the remedy for a
 * compromised one), so the form says so before you submit rather than
 * surprising you with a sign-in screen afterwards.
 */

import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { ApiError, api } from "@/lib/api";
import { useToast } from "@/components/Toaster";
import { Button, Field, Notice } from "@/components/ui";
import { Avatar } from "@/components/Avatar";
import { Icon } from "@/components/Icon";
import type { AppUser } from "@/lib/types";

const COMMON_ZONES = [
  "UTC",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Karachi",
  "Asia/Kolkata",
  "Asia/Dubai",
  "Asia/Singapore",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Australia/Sydney",
];

export default function SettingsPage() {
  const { user, refreshUser, logout } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [profile, setProfile] = useState({ full_name: "", job_title: "", timezone: "UTC" });
  const [profileErrors, setProfileErrors] = useState<Record<string, string[]>>({});

  useEffect(() => {
    if (user) {
      setProfile({
        full_name: user.full_name,
        job_title: user.job_title ?? "",
        timezone: user.timezone || "UTC",
      });
    }
  }, [user]);

  const saveProfile = useMutation({
    mutationFn: () =>
      api.patch<AppUser>("/users/me", {
        full_name: profile.full_name,
        job_title: profile.job_title || null,
        timezone: profile.timezone,
      }),
    onSuccess: async () => {
      setProfileErrors({});
      await refreshUser();
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      toast.success("Profile saved");
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setProfileErrors(err.fieldErrors);
        if (Object.keys(err.fieldErrors).length === 0) toast.error(err.message);
      } else {
        toast.error("Could not save your profile.");
      }
    },
  });

  if (!user) return null;

  // The browser's own zone, offered when it is not already in the short list.
  const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const zones = Array.from(new Set([...COMMON_ZONES, detected, profile.timezone].filter(Boolean)));

  const dirty =
    profile.full_name !== user.full_name ||
    (profile.job_title || "") !== (user.job_title ?? "") ||
    profile.timezone !== user.timezone;

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>Account</h1>
          <p className="lede">Your profile and password.</p>
        </div>
      </header>

      <div className="settings-grid">
        <section className="card">
          <div className="identity">
            <Avatar name={user.full_name} size="lg" />
            <div>
              <strong>{user.full_name}</strong>
              <span className="muted">{user.email}</span>
            </div>
            {user.is_email_verified ? (
              <span className="badge badge-ok">
                <Icon name="check" size={11} />
                verified
              </span>
            ) : (
              <span className="badge badge-warn">unverified</span>
            )}
          </div>

          <dl className="fact-list">
            <div>
              <dt>Organization</dt>
              <dd>{user.organization_name ?? "Platform account"}</dd>
            </div>
            <div>
              <dt>Roles</dt>
              <dd>{user.roles.map((r) => r.name).join(", ") || "none"}</dd>
            </div>
            <div>
              <dt>Permissions</dt>
              <dd>
                {Object.keys(user.permissions).length} granted ·{" "}
                <Link to="/access">see what they allow</Link>
              </dd>
            </div>
          </dl>
        </section>

        <form
          className="card"
          onSubmit={(e) => {
            e.preventDefault();
            saveProfile.mutate();
          }}
        >
          <h2>Profile</h2>
          <p className="muted">
            Your email is your sign-in identity and is changed by an administrator.
          </p>

          <Field
            label="Full name"
            name="full_name"
            required
            value={profile.full_name}
            onChange={(e) => setProfile((p) => ({ ...p, full_name: e.target.value }))}
            error={profileErrors.full_name?.[0]}
          />
          <Field
            label="Job title"
            name="job_title"
            value={profile.job_title}
            onChange={(e) => setProfile((p) => ({ ...p, job_title: e.target.value }))}
            error={profileErrors.job_title?.[0]}
            placeholder="Senior Engineer"
          />
          <div className="field">
            <label htmlFor="timezone">Time zone</label>
            <select
              id="timezone"
              value={profile.timezone}
              onChange={(e) => setProfile((p) => ({ ...p, timezone: e.target.value }))}
            >
              {zones.map((zone) => (
                <option key={zone} value={zone}>
                  {zone === detected ? `${zone} (detected)` : zone}
                </option>
              ))}
            </select>
          </div>

          <div className="row-actions-left">
            <Button type="submit" loading={saveProfile.isPending} disabled={!dirty}>
              Save changes
            </Button>
            {dirty && (
              <button
                type="button"
                className="link-button"
                onClick={() =>
                  setProfile({
                    full_name: user.full_name,
                    job_title: user.job_title ?? "",
                    timezone: user.timezone || "UTC",
                  })
                }
              >
                discard
              </button>
            )}
          </div>
        </form>

        <PasswordForm onDone={() => void logout()} />
      </div>
    </div>
  );
}

function PasswordForm({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({ current: "", next: "", confirm: "" });
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [mismatch, setMismatch] = useState<string | undefined>();
  const [done, setDone] = useState(false);

  const change = useMutation({
    mutationFn: () =>
      api.post<{ message: string }>("/auth/change-password", {
        current_password: form.current,
        new_password: form.next,
      }),
    onSuccess: (result) => {
      setDone(true);
      toast.success("Password changed", result.message);
      // The server has already revoked every session, this one included. Give
      // the message a moment to be read, then land on the sign-in page rather
      // than letting the next request fail with a confusing 401.
      window.setTimeout(onDone, 2200);
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors);
        if (Object.keys(err.fieldErrors).length === 0) toast.error(err.message);
      } else {
        toast.error("Could not change your password.");
      }
    },
  });

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setErrors({});
    setMismatch(undefined);
    if (form.next !== form.confirm) {
      setMismatch("The two passwords do not match.");
      return;
    }
    change.mutate();
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Password</h2>

      {done ? (
        <Notice kind="success" title="Password changed">
          Every session was signed out, including this one. Taking you to the sign-in page.
        </Notice>
      ) : (
        <>
          <Notice kind="info">
            Changing your password signs out every device, including this one. You will need
            to sign in again straight away.
          </Notice>

          <Field
            label="Current password"
            name="current_password"
            type="password"
            autoComplete="current-password"
            required
            value={form.current}
            onChange={(e) => setForm((f) => ({ ...f, current: e.target.value }))}
            error={errors.current_password?.[0]}
          />
          <Field
            label="New password"
            name="new_password"
            type="password"
            autoComplete="new-password"
            required
            value={form.next}
            onChange={(e) => setForm((f) => ({ ...f, next: e.target.value }))}
            error={errors.new_password?.[0]}
            hint="At least 12 characters. Length matters more than symbols."
          />
          <Field
            label="Confirm new password"
            name="confirm_password"
            type="password"
            autoComplete="new-password"
            required
            value={form.confirm}
            onChange={(e) => setForm((f) => ({ ...f, confirm: e.target.value }))}
            error={mismatch}
          />

          <Button
            type="submit"
            variant="secondary"
            loading={change.isPending}
            disabled={!form.current || !form.next || !form.confirm}
          >
            Change password
          </Button>
        </>
      )}
    </form>
  );
}
