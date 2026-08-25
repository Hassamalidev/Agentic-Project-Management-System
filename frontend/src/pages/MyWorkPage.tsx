/**
 * The landing page.
 *
 * Previously this slot held the permission inspector — useful, but a debugging
 * view is a strange first screen for a delivery tool. It moved to /access, and
 * this answers the question someone actually opens the app with: what is on me
 * right now, and what is overdue or blocked.
 *
 * Everything here comes from one scoped request. `GET /tasks?assignee_id=me`
 * already spans projects and already respects the caller's scope, so no new
 * endpoint was needed.
 */

import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { ApiError, api } from "@/lib/api";
import { Icon } from "@/components/Icon";
import { EmptyState, Notice, Spinner } from "@/components/ui";
import { trimPoints } from "@/components/Avatar";
import type { Page } from "@/lib/types";
import type { Task } from "@/lib/pm-types";

const PRIORITY_ORDER: Record<string, number> = {
  urgent: 0,
  high: 1,
  medium: 2,
  low: 3,
  lowest: 4,
};

export default function MyWorkPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const mine = useQuery({
    queryKey: ["my-work", user?.id],
    queryFn: () => api.get<Page<Task>>("/tasks", { assignee_id: user!.id, limit: 100 }),
    enabled: Boolean(user?.id),
  });

  const groups = useMemo(() => {
    const open = (mine.data?.items ?? []).filter((t) => t.state_category !== "done");
    const today = new Date(new Date().toDateString());

    const byPriority = (a: Task, b: Task) =>
      (PRIORITY_ORDER[a.priority] ?? 9) - (PRIORITY_ORDER[b.priority] ?? 9);

    // A partition, not four independent filters. An in-progress task that is
    // also overdue belongs in exactly one column, or the counts double-count it
    // and the header claims more work than exists.
    const blocked: Task[] = [];
    const overdue: Task[] = [];
    const inProgress: Task[] = [];
    const upNext: Task[] = [];

    for (const task of open) {
      const isOverdue = Boolean(task.due_date && new Date(task.due_date) < today);
      if (task.is_blocked) blocked.push(task);
      else if (isOverdue) overdue.push(task);
      else if (task.state_category === "in_progress") inProgress.push(task);
      else upNext.push(task);
    }

    return {
      open,
      blocked: blocked.sort(byPriority),
      overdue: overdue.sort(byPriority),
      inProgress: inProgress.sort(byPriority),
      upNext: upNext.sort(byPriority),
    };
  }, [mine.data]);

  const openCount = groups.open.length;

  const points = groups.open.reduce(
    (sum, t) => sum + (t.story_points ? Number(t.story_points) : 0),
    0,
  );

  const doneThisView = (mine.data?.items ?? []).filter((t) => t.state_category === "done").length;

  if (!user) return null;

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>{greeting()}, {user.full_name.split(" ")[0]}</h1>
          <p className="lede">
            {/* Claiming "nothing assigned" before the request lands reads as a
                fact rather than a spinner, so the empty case waits for data. */}
            {mine.isLoading
              ? "Gathering what is assigned to you…"
              : openCount === 0
                ? "Nothing is assigned to you right now."
                : `${openCount} open ${openCount === 1 ? "task" : "tasks"} assigned to you across your projects.`}
          </p>
        </div>
      </header>

      {!user.is_email_verified && (
        <Notice kind="warning" title="Email not verified">
          Some actions, such as inviting teammates, stay locked until you confirm your address.
          Check your inbox for the verification link.
        </Notice>
      )}

      <div className="grid-3">
        <div className="card stat">
          <span className="stat-label">Open tasks</span>
          <span className="stat-value">{mine.isLoading ? "…" : openCount}</span>
          <span className="muted">assigned to you</span>
        </div>
        <div className="card stat">
          <span className="stat-label">Story points</span>
          <span className="stat-value">{mine.isLoading ? "…" : points || "—"}</span>
          <span className="muted">estimated, still open</span>
        </div>
        <div className="card stat">
          <span className="stat-label">Needs attention</span>
          <span className={`stat-value${groups.blocked.length + groups.overdue.length ? " accent" : ""}`}>
            {mine.isLoading ? "…" : groups.blocked.length + groups.overdue.length}
          </span>
          <span className="muted">blocked or overdue</span>
        </div>
      </div>

      {mine.isLoading && <Spinner />}
      {mine.isError && (
        <Notice kind="error" title="Could not load your work">
          {mine.error instanceof ApiError ? mine.error.message : "Unknown error."}
        </Notice>
      )}

      {mine.data && openCount === 0 && (
        <div className="card">
          <EmptyState title="Your queue is clear." icon="check">
            {doneThisView > 0
              ? `You have ${doneThisView} completed ${doneThisView === 1 ? "task" : "tasks"}. Pick up something new from a project board.`
              : "Nothing is assigned to you yet. Open a project board to see what the team is working on."}
            <div style={{ marginTop: "0.75rem" }}>
              <Link to="/projects" className="btn btn-secondary btn-sm">
                Browse projects
              </Link>
            </div>
          </EmptyState>
        </div>
      )}

      {openCount > 0 && (
        <div className="work-columns">
          <WorkGroup
            title="Blocked"
            hint="waiting on an unfinished dependency"
            tone="danger"
            tasks={groups.blocked}
            onOpen={(t) => navigate(`/projects/${t.project_id}?task=${t.id}`)}
          />
          <WorkGroup
            title="Overdue"
            hint="past the due date"
            tone="warn"
            tasks={groups.overdue}
            onOpen={(t) => navigate(`/projects/${t.project_id}?task=${t.id}`)}
          />
          <WorkGroup
            title="In progress"
            tasks={groups.inProgress}
            onOpen={(t) => navigate(`/projects/${t.project_id}?task=${t.id}`)}
          />
          <WorkGroup
            title="Up next"
            tasks={groups.upNext}
            onOpen={(t) => navigate(`/projects/${t.project_id}?task=${t.id}`)}
          />
        </div>
      )}
    </div>
  );
}

function WorkGroup({
  title,
  hint,
  tone,
  tasks,
  onOpen,
}: {
  title: string;
  hint?: string;
  tone?: "danger" | "warn";
  tasks: Task[];
  onOpen: (task: Task) => void;
}) {
  // An empty group is noise on a dashboard; only show what there is to act on.
  if (tasks.length === 0) return null;

  return (
    <section className="card">
      <div className="card-header" style={{ marginBottom: "0.7rem" }}>
        <div>
          <h2 style={{ fontSize: "var(--text-md)" }}>
            {title}
            <span
              className={`badge ${tone === "danger" ? "badge-denied" : tone === "warn" ? "badge-warn" : "badge-muted"}`}
            >
              {tasks.length}
            </span>
          </h2>
          {hint && <p className="muted" style={{ margin: 0 }}>{hint}</p>}
        </div>
      </div>
      <div className="work-list">
        {tasks.map((task) => (
          <button key={task.id} className="work-item" onClick={() => onOpen(task)}>
            <div className="work-item-main">
              <span className="work-item-title">{task.title}</span>
              <span className="work-item-sub">
                <span className="mono">{task.key}</span>
                <span>{task.state_slug.replace(/_/g, " ")}</span>
                {task.story_points && <span>{trimPoints(task.story_points)} pts</span>}
                {task.due_date && (
                  <span style={{ display: "inline-flex", gap: "0.2rem", alignItems: "center" }}>
                    <Icon name="calendar" size={11} />
                    {new Date(task.due_date).toLocaleDateString(undefined, {
                      month: "short",
                      day: "numeric",
                    })}
                  </span>
                )}
              </span>
            </div>
            <Icon name="chevron-right" size={14} />
          </button>
        ))}
      </div>
    </section>
  );
}

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}
