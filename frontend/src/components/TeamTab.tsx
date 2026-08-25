/**
 * Project membership editor.
 *
 * This is the control that makes project-scoped permissions concrete: a Project
 * Manager or Developer can only reach projects they belong to, so adding
 * someone here is what grants them access to this project's board at all.
 * Editing is gated on `project:manage`, which Developers do not hold.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { ApiError, api } from "@/lib/api";
import { Button, Notice } from "@/components/ui";
import { initials } from "@/components/TaskCard";
import type { Page } from "@/lib/types";
import type { AppUser } from "@/lib/types";
import type { MemberSummary, ProjectDetail } from "@/lib/pm-types";

export function TeamTab({
  project,
  onChanged,
}: {
  project: ProjectDetail;
  onChanged: () => void;
}) {
  const { can, user } = useAuth();
  const canManage = can("project:manage", "project");
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState("");

  // The directory is only fetched when the caller can actually act on it.
  // 100 is the API's maximum page size; an organization larger than that needs
  // a searchable picker rather than a plain select, which is Phase 3 work.
  const directory = useQuery({
    queryKey: ["users", "directory"],
    queryFn: () => api.get<Page<AppUser>>("/users", { limit: 100 }),
    enabled: canManage && can("user:list", "organization"),
  });

  const memberIds = useMemo(
    () => new Set(project.members.map((m) => m.user_id)),
    [project.members],
  );

  // Pending invitees are included deliberately: the API accepts them, and an
  // admin normally staffs a project before everyone has accepted their invite.
  // Only deactivated accounts are excluded, matching the server's own rule.
  const candidates = (directory.data?.items ?? []).filter(
    (u) => !memberIds.has(u.id) && u.status !== "deactivated",
  );

  const setMembers = useMutation({
    mutationFn: (userIds: string[]) =>
      api.put<MemberSummary[]>(`/projects/${project.id}/members`, { user_ids: userIds }),
    onSuccess: () => {
      setSelected("");
      setError(null);
      onChanged();
    },
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : "Could not update the team."),
  });

  const add = (userId: string) =>
    setMembers.mutate([...project.members.map((m) => m.user_id), userId]);

  const remove = (userId: string) =>
    setMembers.mutate(project.members.map((m) => m.user_id).filter((id) => id !== userId));

  return (
    <div className="card">
      <div className="card-header">
        <div>
          <h2>Team</h2>
          <p className="muted">
            Membership is what makes project-scoped permissions concrete. A Project Manager or
            Developer can only reach projects they belong to.
          </p>
        </div>
      </div>

      {error && <Notice kind="error">{error}</Notice>}

      {canManage && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (selected) add(selected);
          }}
        >
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
            aria-label="Add a team member"
            disabled={setMembers.isPending}
          >
            <option value="">Select someone to add…</option>
            {candidates.map((u) => (
              <option key={u.id} value={u.id}>
                {u.full_name} — {u.roles.map((r) => r.name).join(", ") || "no role"}
                {u.status === "pending_invite" ? " (invite pending)" : ""}
              </option>
            ))}
          </select>
          <Button type="submit" disabled={!selected} loading={setMembers.isPending}>
            Add to project
          </Button>
          {candidates.length === 0 && directory.data && (
            <span className="muted">Everyone in the organization is already on this project.</span>
          )}
        </form>
      )}

      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Email</th>
            <th>Job title</th>
            <th>Added</th>
            {canManage && <th aria-label="Actions" />}
          </tr>
        </thead>
        <tbody>
          {project.members.map((m) => (
            <tr key={m.user_id}>
              <td>
                <span className="avatar">{initials(m.full_name)}</span> {m.full_name}
                {m.user_id === project.lead_user_id && (
                  <span className="badge badge-muted">lead</span>
                )}
                {m.user_id === user?.id && <span className="badge badge-muted">you</span>}
                {m.status === "pending_invite" && (
                  <span className="badge badge-warn" title="Has not accepted their invitation yet">
                    pending
                  </span>
                )}
              </td>
              <td>{m.email}</td>
              <td className="muted">{m.job_title ?? "—"}</td>
              <td className="muted">
                {m.added_at ? new Date(m.added_at).toLocaleDateString() : "—"}
              </td>
              {canManage && (
                <td className="row-actions">
                  <Button
                    variant="ghost"
                    disabled={setMembers.isPending}
                    onClick={() => remove(m.user_id)}
                  >
                    Remove
                  </Button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>

      {!canManage && (
        <Notice kind="info">
          Changing the team needs <code>project:manage</code>, which your role does not grant.
        </Notice>
      )}
    </div>
  );
}
