/**
 * Task detail panel.
 *
 * Every editable control is gated on `task.can_edit`, which the server computed
 * by running the caller's own `task:update` scope against this exact row. That
 * is why a Developer sees a read-only panel for a teammate's card but a full
 * editor for their own, without the client having to reimplement scope rules.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/lib/api";
import { Button, Notice, Spinner } from "@/components/ui";
import { initials, trimPoints } from "@/components/TaskCard";
import type { EpicProgress, ProjectDetail, SprintStats, TaskDetail } from "@/lib/pm-types";
import { TYPE_GLYPH, TYPE_LABEL } from "@/lib/pm-types";

export function TaskDrawer({
  taskId,
  project,
  epics,
  sprints,
  onClose,
  onChanged,
}: {
  taskId: string;
  project: ProjectDetail;
  epics: EpicProgress[];
  sprints: SprintStats[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [dirty, setDirty] = useState(false);

  const task = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => api.get<TaskDetail>(`/tasks/${taskId}`),
  });

  useEffect(() => {
    if (task.data) {
      setTitle(task.data.title);
      setDirty(false);
    }
  }, [task.data]);

  // Escape closes the panel, which is what a keyboard user will reach for.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["task", taskId] });
    onChanged();
  };

  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<TaskDetail>(`/tasks/${taskId}`, body),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: (err) =>
      setError(
        err instanceof ApiError
          ? err.code === "out_of_scope"
            ? "Your role only allows editing tasks assigned to you."
            : err.message
          : "Could not save the change.",
      ),
  });

  const setAssignees = useMutation({
    mutationFn: (userIds: string[]) =>
      api.put<TaskDetail>(`/tasks/${taskId}/assignees`, { user_ids: userIds }),
    onSuccess: refresh,
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : "Could not change the assignees."),
  });

  const t = task.data;

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} aria-hidden />
      <aside className="drawer" role="dialog" aria-label="Task detail" aria-modal="true">
        <header className="drawer-head">
          <div>
            {t && (
              <span className="task-key-large">
                <span className={`task-type type-${t.type}`}>{TYPE_GLYPH[t.type]}</span> {t.key}
              </span>
            )}
          </div>
          <button className="link-button" onClick={onClose} aria-label="Close">
            Close
          </button>
        </header>

        {task.isLoading && <Spinner />}
        {task.isError && (
          <Notice kind="error">
            {task.error instanceof ApiError ? task.error.message : "Could not load the task."}
          </Notice>
        )}

        {t && (
          <div className="drawer-body">
            {error && <Notice kind="error">{error}</Notice>}
            {!t.can_edit && (
              <Notice kind="info">
                Read-only. Editing this task needs <code>task:update</code>, and your role grants
                it only for tasks assigned to you.
              </Notice>
            )}

            {t.can_edit ? (
              <div className="field">
                <label htmlFor="drawer-title">Title</label>
                <input
                  id="drawer-title"
                  value={title}
                  onChange={(e) => {
                    setTitle(e.target.value);
                    setDirty(e.target.value !== t.title);
                  }}
                />
                {dirty && (
                  <div className="row-actions-left">
                    <Button
                      onClick={() => patch.mutate({ title })}
                      loading={patch.isPending}
                    >
                      Save title
                    </Button>
                    <button
                      className="link-button"
                      onClick={() => {
                        setTitle(t.title);
                        setDirty(false);
                      }}
                    >
                      cancel
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <h2>{t.title}</h2>
            )}

            {t.description && <p className="drawer-description">{t.description}</p>}

            <dl className="drawer-fields">
              <Row label="Status">
                <select
                  value={t.state_id}
                  disabled={!t.can_edit || patch.isPending}
                  onChange={(e) => patch.mutate({ state_id: e.target.value })}
                >
                  {project.states.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </Row>

              <Row label="Priority">
                <select
                  value={t.priority}
                  disabled={!t.can_edit || patch.isPending}
                  onChange={(e) => patch.mutate({ priority: e.target.value })}
                >
                  {["urgent", "high", "medium", "low", "lowest"].map((p) => (
                    <option key={p} value={p}>
                      {p[0].toUpperCase() + p.slice(1)}
                    </option>
                  ))}
                </select>
              </Row>

              <Row label="Type">
                <span>{TYPE_LABEL[t.type]}</span>
              </Row>

              <Row label="Assignees">
                <select
                  value={t.assignees[0]?.user_id ?? ""}
                  disabled={!t.can_edit || setAssignees.isPending}
                  onChange={(e) => setAssignees.mutate(e.target.value ? [e.target.value] : [])}
                >
                  <option value="">Unassigned</option>
                  {project.members.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.full_name}
                    </option>
                  ))}
                </select>
                {t.assignees.length > 1 && (
                  <div className="avatars">
                    {t.assignees.map((a) => (
                      <span key={a.user_id} className="avatar" title={a.full_name}>
                        {initials(a.full_name)}
                      </span>
                    ))}
                  </div>
                )}
              </Row>

              <Row label="Epic">
                <select
                  value={t.epic_id ?? ""}
                  disabled={!t.can_edit || patch.isPending}
                  onChange={(e) => patch.mutate({ epic_id: e.target.value || null })}
                >
                  <option value="">No epic</option>
                  {epics.map((ep) => (
                    <option key={ep.id} value={ep.id}>
                      {ep.name}
                    </option>
                  ))}
                </select>
              </Row>

              <Row label="Sprint">
                <select
                  value={t.sprint_id ?? ""}
                  disabled={!t.can_edit || patch.isPending}
                  onChange={(e) => patch.mutate({ sprint_id: e.target.value || null })}
                >
                  <option value="">Backlog</option>
                  {sprints.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                      {s.status === "active" ? " (active)" : ""}
                    </option>
                  ))}
                </select>
              </Row>

              <Row label="Story points">
                <span>{t.story_points ? trimPoints(t.story_points) : "-"}</span>
              </Row>

              <Row label="Due">
                <span>{t.due_date ? new Date(t.due_date).toLocaleDateString() : "-"}</span>
              </Row>

              {t.started_at && (
                <Row label="Started">
                  <span className="muted">{new Date(t.started_at).toLocaleString()}</span>
                </Row>
              )}
              {t.completed_at && (
                <Row label="Completed">
                  <span className="muted">{new Date(t.completed_at).toLocaleString()}</span>
                </Row>
              )}
            </dl>

            {t.subtasks.length > 0 && (
              <section>
                <h3>
                  Subtasks ({t.done_subtask_count}/{t.subtask_count})
                </h3>
                <ul className="link-list">
                  {t.subtasks.map((s) => (
                    <li key={s.id}>
                      <code>{s.key}</code> {s.title}
                      <span className={`badge cat-${s.state_category}`}>{s.state_slug}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {(t.dependencies.blocked_by.length > 0 ||
              t.dependencies.blocks.length > 0 ||
              t.dependencies.related.length > 0) && (
              <section>
                <h3>Dependencies</h3>
                <DepList title="Blocked by" links={t.dependencies.blocked_by} warn />
                <DepList title="Blocks" links={t.dependencies.blocks} />
                <DepList title="Related" links={t.dependencies.related} />
              </section>
            )}
          </div>
        )}
      </aside>
    </>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="drawer-row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function DepList({
  title,
  links,
  warn = false,
}: {
  title: string;
  links: { id: string; task_key: string; task_title: string; task_state: string; is_done: boolean }[];
  warn?: boolean;
}) {
  if (links.length === 0) return null;
  return (
    <div className="dep-group">
      <h4 className="muted">{title}</h4>
      <ul className="link-list">
        {links.map((l) => (
          <li key={l.id}>
            <code>{l.task_key}</code> {l.task_title}
            <span className={`badge ${l.is_done ? "badge-ok" : warn ? "badge-denied" : "badge-muted"}`}>
              {l.task_state}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
