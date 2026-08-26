/** User directory, invitations, role assignment and status changes. */

import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { Can } from "@/auth/Can";
import { ApiError, api } from "@/lib/api";
import { Button, EmptyState, Field, Notice, Spinner } from "@/components/ui";
import { useToast } from "@/components/Toaster";
import type { AppUser, Page, Role, UserStatus } from "@/lib/types";

export default function UsersPage() {
  const { user: me, can } = useAuth();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const toast = useToast();

  const users = useQuery({
    queryKey: ["users", search],
    queryFn: () => api.get<Page<AppUser>>("/users", { search, limit: 100 }),
  });

  const roles = useQuery({
    queryKey: ["roles"],
    queryFn: () => api.get<Page<Role>>("/roles"),
    enabled: can("role:list", "organization"),
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["users"] });

  const setRoles = useMutation({
    mutationFn: ({ id, slugs }: { id: string; slugs: string[] }) =>
      api.patch<AppUser>(`/users/${id}/roles`, { role_slugs: slugs }),
    onSuccess: (updated) => {
      toast.success(
        `${updated.full_name} updated`,
        `Now holds: ${updated.roles.map((r) => r.name).join(", ") || "no roles"}.`,
      );
      void invalidate();
    },
    onError: (err) =>
      toast.error(err instanceof ApiError ? err.message : "Could not update roles."),
  });

  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: UserStatus }) =>
      api.patch<AppUser>(`/users/${id}/status`, { status }),
    onSuccess: (updated) => {
      toast.success(`${updated.full_name} is now ${updated.status}.`);
      void invalidate();
    },
    onError: (err) =>
      toast.error(err instanceof ApiError ? err.message : "Could not change status."),
  });

  const assignableRoles = (roles.data?.items ?? []).filter((r) => !r.is_platform_role);

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>People</h1>
          <p className="muted">
            {users.data ? `${users.data.total} in your organization` : "Loading…"}
          </p>
        </div>
        <Can permission="user:create" minScope="organization">
          <Button onClick={() => setInviteOpen((v) => !v)}>
            {inviteOpen ? "Cancel" : "Invite person"}
          </Button>
        </Can>
      </header>


      {inviteOpen && (
        <InviteForm
          roles={assignableRoles}
          onDone={(message) => {
            setInviteOpen(false);
            toast.success(message);
            void invalidate();
          }}
          // A link the server could not email has to be copied by hand, so the
          // form stays open holding it. A toast would take it away mid-copy.
          onManualInvite={invalidate}
          onError={(message) => toast.error(message)}
        />
      )}

      <div className="card">
        <div className="card-header">
          <input
            className="search"
            placeholder="Search by name or email"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search people"
          />
        </div>

        {users.isLoading && <Spinner />}
        {users.isError && (
          <Notice kind="error">
            {users.error instanceof ApiError ? users.error.message : "Could not load people."}
          </Notice>
        )}

        {users.data && users.data.items.length === 0 && (
          <EmptyState title="Nobody matches that search." />
        )}

        {users.data && users.data.items.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Roles</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {users.data.items.map((u) => {
                const isSelf = u.id === me?.id;
                return (
                  <tr key={u.id}>
                    <td>
                      <strong>{u.full_name}</strong>
                      {isSelf && <span className="badge badge-muted">you</span>}
                      {u.job_title && <div className="muted">{u.job_title}</div>}
                    </td>
                    <td>
                      {u.email}
                      {!u.is_email_verified && (
                        <span className="badge badge-warn">unverified</span>
                      )}
                    </td>
                    <td>
                      <Can
                        permission="role:assign"
                        minScope="organization"
                        fallback={
                          <span>{u.roles.map((r) => r.name).join(", ") || "-"}</span>
                        }
                      >
                        {isSelf ? (
                          // The API refuses this too: an Admin who could drop their
                          // own admin role could lock the organization out of user
                          // management entirely.
                          <span title="You cannot change your own roles">
                            {u.roles.map((r) => r.name).join(", ") || "-"}
                          </span>
                        ) : (
                          <select
                            value={u.roles[0]?.slug ?? ""}
                            disabled={setRoles.isPending}
                            onChange={(e) =>
                              setRoles.mutate({
                                id: u.id,
                                slugs: e.target.value ? [e.target.value] : [],
                              })
                            }
                          >
                            <option value="">No role</option>
                            {assignableRoles.map((r) => (
                              <option key={r.id} value={r.slug}>
                                {r.name}
                              </option>
                            ))}
                          </select>
                        )}
                      </Can>
                    </td>
                    <td>
                      <span className={`badge status-${u.status}`}>
                        {u.status.replace(/_/g, " ")}
                      </span>
                    </td>
                    <td className="row-actions">
                      <Can permission="user:manage" minScope="organization">
                        {!isSelf && u.status === "active" && (
                          <Button
                            variant="ghost"
                            onClick={() => setStatus.mutate({ id: u.id, status: "suspended" })}
                          >
                            Suspend
                          </Button>
                        )}
                        {!isSelf && u.status === "suspended" && (
                          <Button
                            variant="ghost"
                            onClick={() => setStatus.mutate({ id: u.id, status: "active" })}
                          >
                            Reactivate
                          </Button>
                        )}
                      </Can>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function InviteForm({
  roles,
  onDone,
  onManualInvite,
  onError,
}: {
  roles: Role[];
  onDone: (message: string) => void;
  onManualInvite: () => void;
  onError: (message: string) => void;
}) {
  const [form, setForm] = useState({ email: "", full_name: "", job_title: "", role: "developer" });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  // Present only where the server has no mail provider: the account exists and
  // needs activating, but nothing was sent, so the link is handed back here.
  const [manual, setManual] = useState<{ email: string; url: string } | null>(null);

  const invite = useMutation({
    mutationFn: () =>
      api.post<AppUser & { invite_url?: string }>("/users/invite", {
        email: form.email,
        full_name: form.full_name,
        job_title: form.job_title || undefined,
        role_slugs: [form.role],
      }),
    onSuccess: (created) => {
      if (created.invite_url) {
        setManual({ email: created.email, url: created.invite_url });
        onManualInvite();
        return;
      }
      onDone(`Invitation sent to ${created.email}. They set their own password.`);
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors);
        if (Object.keys(err.fieldErrors).length === 0) onError(err.message);
      } else {
        onError("Could not send the invitation.");
      }
    },
  });

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setFieldErrors({});
    invite.mutate();
  }

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  if (manual) {
    return (
      <div className="card">
        <h2>Invitation created</h2>
        <Notice kind="warning" title="This server cannot send email">
          The account for {manual.email} exists but nothing was sent. Give them this link
          yourself; it activates the account and lets them set a password.
          <a className="manual-link" href={manual.url}>
            {manual.url}
          </a>
        </Notice>
        <Button variant="secondary" onClick={() => setManual(null)}>
          Invite someone else
        </Button>
      </div>
    );
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Invite someone</h2>
      <p className="muted">
        They receive an email and choose their own password. No password is ever set on
        their behalf.
      </p>
      <div className="form-row">
        <Field
          label="Email"
          name="email"
          type="email"
          required
          value={form.email}
          onChange={set("email")}
          error={fieldErrors.email?.[0]}
        />
        <Field
          label="Full name"
          name="full_name"
          required
          value={form.full_name}
          onChange={set("full_name")}
          error={fieldErrors.full_name?.[0]}
        />
      </div>
      <div className="form-row">
        <Field
          label="Job title"
          name="job_title"
          value={form.job_title}
          onChange={set("job_title")}
        />
        <div className="field">
          <label htmlFor="invite-role">Role</label>
          <select id="invite-role" value={form.role} onChange={set("role")}>
            {roles.map((r) => (
              <option key={r.id} value={r.slug}>
                {r.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <Button type="submit" loading={invite.isPending}>
        Send invitation
      </Button>
    </form>
  );
}
