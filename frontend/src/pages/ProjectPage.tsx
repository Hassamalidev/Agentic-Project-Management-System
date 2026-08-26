/** One project: board, backlog, sprints, epics and team. */

import { useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { Can } from "@/auth/Can";
import { ApiError, api } from "@/lib/api";
import { Icon } from "@/components/Icon";
import { Board, type MovePayload } from "@/components/Board";
import { TaskDrawer } from "@/components/TaskDrawer";
import { NewTaskForm } from "@/components/NewTaskForm";
import { TeamTab } from "@/components/TeamTab";
import { InsightsTab } from "@/components/InsightsTab";
import { initials, trimPoints } from "@/components/TaskCard";
import { Button, EmptyState, Notice, Spinner } from "@/components/ui";
import { SCOPE_RANK, type Page } from "@/lib/types";
import type {
  Board as BoardData,
  EpicProgress,
  ProjectDetail,
  SprintStats,
  Task,
} from "@/lib/pm-types";

type Tab = "board" | "backlog" | "sprints" | "epics" | "insights" | "team";

export default function ProjectPage() {
  const { projectId = "" } = useParams();
  const { scopeFor, user } = useAuth();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("board");
  const [sprintFilter, setSprintFilter] = useState<string>("");
  const [epicFilter, setEpicFilter] = useState<string>("");
  const [search, setSearch] = useState("");
  const [onlyMine, setOnlyMine] = useState(false);
  const [openTaskId, setOpenTaskId] = useState<string | null>(null);
  const [composing, setComposing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [movingId, setMovingId] = useState<string | null>(null);

  const project = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.get<ProjectDetail>(`/projects/${projectId}`),
  });

  const board = useQuery({
    queryKey: ["board", projectId, sprintFilter, epicFilter, search, onlyMine],
    queryFn: () =>
      api.get<BoardData>(`/projects/${projectId}/board`, {
        sprint_id: sprintFilter || undefined,
        epic_id: epicFilter || undefined,
        search: search.trim() || undefined,
        // Filtering happens server-side so a large board does not have to be
        // shipped in full and then thrown away in the browser.
        assignee_id: onlyMine ? user?.id : undefined,
      }),
    enabled: tab === "board",
  });

  const sprints = useQuery({
    queryKey: ["sprints", projectId],
    queryFn: () => api.get<SprintStats[]>(`/projects/${projectId}/sprints`),
  });

  const epics = useQuery({
    queryKey: ["epics", projectId],
    queryFn: () => api.get<EpicProgress[]>(`/projects/${projectId}/epics`),
    enabled: tab === "epics" || tab === "board" || tab === "insights" || composing,
  });

  const backlog = useQuery({
    queryKey: ["backlog", projectId],
    queryFn: () =>
      api.get<Page<Task>>("/tasks", { project_id: projectId, backlog_only: true, limit: 100 }),
    enabled: tab === "backlog",
  });

  // Mirrors app/permissions/scoping.py:task_filter for the ASSIGNED case, so a
  // card is draggable exactly when PATCH /tasks/{id} would succeed.
  const moveScope = scopeFor("task:update");
  const canMoveTask = (t: Task) => {
    if (moveScope === "none") return false;
    if (SCOPE_RANK[moveScope] >= SCOPE_RANK.project) return true;
    if (moveScope === "assigned") {
      return t.assignees.some((a) => a.user_id === user?.id) || t.reporter_id === user?.id;
    }
    if (moveScope === "own") return t.reporter_id === user?.id;
    return false;
  };

  const refreshBoard = () => {
    void queryClient.invalidateQueries({ queryKey: ["board", projectId] });
    void queryClient.invalidateQueries({ queryKey: ["backlog", projectId] });
    void queryClient.invalidateQueries({ queryKey: ["sprints", projectId] });
  };

  const move = useMutation({
    mutationFn: (payload: MovePayload) =>
      api.post<Task>(`/tasks/${payload.taskId}/move`, {
        state_id: payload.stateId,
        previous_task_id: payload.previousTaskId,
        next_task_id: payload.nextTaskId,
      }),
    onMutate: async (payload) => {
      setMovingId(payload.taskId);
      setError(null);
      const key = ["board", projectId, sprintFilter, epicFilter, search, onlyMine];
      await queryClient.cancelQueries({ queryKey: key });
      const previous = queryClient.getQueryData<BoardData>(key);
      if (previous) {
        // Optimistic reposition so the card does not snap back while the
        // request is in flight - which on a cold Render instance can be a
        // second or more.
        queryClient.setQueryData<BoardData>(key, applyMove(previous, payload));
      }
      return { previous, key };
    },
    onError: (err, _payload, context) => {
      if (context?.previous) queryClient.setQueryData(context.key, context.previous);
      setError(
        err instanceof ApiError
          ? err.code === "out_of_scope"
            ? "You can only move tasks assigned to you."
            : err.message
          : "Could not move the task.",
      );
    },
    onSettled: () => {
      setMovingId(null);
      refreshBoard();
    },
  });

  if (project.isLoading) return <Spinner />;
  if (project.isError) {
    const err = project.error;
    return (
      <Notice kind="error" title="Could not open this project">
        {err instanceof ApiError && err.status === 404
          ? "It does not exist, or you are not a member of it. Project access follows membership."
          : err instanceof ApiError
            ? err.message
            : "Unknown error."}
      </Notice>
    );
  }
  if (!project.data) return null;
  const p = project.data;
  const activeSprint = sprints.data?.find((s) => s.status === "active") ?? null;

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <div className="project-title">
            <span className="project-key" style={{ background: p.color }}>
              {p.key}
            </span>
            <h1>{p.name}</h1>
            <span className={`badge status-${p.status}`}>{p.status.replace(/_/g, " ")}</span>
          </div>
          <p className="muted">
            {p.open_task_count} open of {p.task_count} tasks
            {p.lead && <> · Lead {p.lead.full_name}</>}
            {activeSprint && <> · {activeSprint.name} in progress</>}
            {!p.is_member && <> · you are viewing this as an administrator</>}
          </p>
        </div>
        <Can permission="task:create" minScope="project">
          <Button onClick={() => setComposing((v) => !v)}>
            {composing ? "Cancel" : "New task"}
          </Button>
        </Can>
      </header>

      {error && (
        <Notice kind="error">
          {error}{" "}
          <button className="link-button" onClick={() => setError(null)}>
            dismiss
          </button>
        </Notice>
      )}

      {composing && (
        <NewTaskForm
          project={p}
          epics={epics.data ?? []}
          sprints={sprints.data ?? []}
          onCreated={() => {
            setComposing(false);
            refreshBoard();
            void queryClient.invalidateQueries({ queryKey: ["project", projectId] });
          }}
          onError={setError}
        />
      )}

      <div className="tabs">
        {(["board", "backlog", "sprints", "epics", "insights", "team"] as Tab[]).map((t) => (
          <button
            key={t}
            className={tab === t ? "tab active" : "tab"}
            onClick={() => setTab(t)}
          >
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>

      {tab === "board" && (
        <div className="board-toolbar">
          <input
            className="search"
            placeholder="Filter cards by title or number…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Filter cards"
          />

          <button
            type="button"
            className={onlyMine ? "filter-chip on" : "filter-chip"}
            onClick={() => setOnlyMine((v) => !v)}
            aria-pressed={onlyMine}
          >
            <Icon name={onlyMine ? "check" : "people"} size={13} />
            Only mine
          </button>

          {sprints.data && sprints.data.length > 0 && (
            <select
              value={sprintFilter}
              onChange={(e) => setSprintFilter(e.target.value)}
              aria-label="Filter board by sprint"
            >
              <option value="">All open work</option>
              {sprints.data.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                  {s.status === "active" ? " (active)" : ""}
                </option>
              ))}
            </select>
          )}

          {epics.data && epics.data.length > 0 && (
            <select
              value={epicFilter}
              onChange={(e) => setEpicFilter(e.target.value)}
              aria-label="Filter board by epic"
            >
              <option value="">All epics</option>
              {epics.data.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.name}
                </option>
              ))}
            </select>
          )}

          {(search || onlyMine || sprintFilter || epicFilter) && (
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setSearch("");
                setOnlyMine(false);
                setSprintFilter("");
                setEpicFilter("");
              }}
            >
              clear filters
            </button>
          )}

          {board.data && (
            <span className="muted" style={{ marginLeft: "auto" }}>
              {board.data.total_tasks} {board.data.total_tasks === 1 ? "card" : "cards"}
            </span>
          )}
        </div>
      )}

      {tab === "board" && (
        <>
          {board.isLoading && <Spinner />}
          {board.isError && (
            <Notice kind="error">
              {board.error instanceof ApiError ? board.error.message : "Could not load the board."}
            </Notice>
          )}
          {board.data && (
            <>
              {moveScope === "none" && (
                <Notice kind="info">
                  This board is read-only for you. Moving a card needs{" "}
                  <code>task:update</code>, which your role does not grant.
                </Notice>
              )}
              {moveScope === "assigned" && (
                <Notice kind="info">
                  You can move the cards assigned to you or raised by you. Your role grants{" "}
                  <code>task:update</code> at <code>assigned</code> scope, so other cards are
                  read-only and are not draggable.
                </Notice>
              )}
              <Board
                board={board.data}
                canMoveTask={canMoveTask}
                onMove={(payload) => move.mutate(payload)}
                onOpenTask={setOpenTaskId}
                movingTaskId={movingId}
              />
            </>
          )}
        </>
      )}

      {tab === "backlog" && (
        <div className="card">
          <h2>Backlog</h2>
          <p className="muted">Tasks not yet attached to any sprint.</p>
          {backlog.isLoading && <Spinner />}
          {backlog.data && backlog.data.items.length === 0 && (
            <EmptyState title="The backlog is empty." />
          )}
          {backlog.data && backlog.data.items.length > 0 && (
            <table className="table">
              <thead>
                <tr>
                  <th>Key</th>
                  <th>Title</th>
                  <th>Priority</th>
                  <th>Points</th>
                  <th>Assignees</th>
                </tr>
              </thead>
              <tbody>
                {backlog.data.items.map((t) => (
                  <tr key={t.id} className="clickable" onClick={() => setOpenTaskId(t.id)}>
                    <td>
                      <code>{t.key}</code>
                    </td>
                    <td>{t.title}</td>
                    <td>
                      <span className={`badge prio-badge-${t.priority}`}>{t.priority}</span>
                    </td>
                    <td>{t.story_points ? trimPoints(t.story_points) : "-"}</td>
                    <td>
                      <div className="avatars">
                        {t.assignees.map((a) => (
                          <span key={a.user_id} className="avatar" title={a.full_name}>
                            {initials(a.full_name)}
                          </span>
                        ))}
                        {t.assignees.length === 0 && <span className="muted">Unassigned</span>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {tab === "sprints" && (
        <SprintsTab
          projectId={projectId}
          sprints={sprints.data ?? []}
          loading={sprints.isLoading}
          onChanged={() => {
            void queryClient.invalidateQueries({ queryKey: ["sprints", projectId] });
            refreshBoard();
          }}
          onError={setError}
        />
      )}

      {tab === "epics" && (
        <div className="stack">
          {epics.isLoading && <Spinner />}
          {epics.data && epics.data.length === 0 && (
            <EmptyState title="No epics yet.">
              Epics group scope. A single epic can span several sprints.
            </EmptyState>
          )}
          {epics.data?.map((e) => {
            const pct = e.task_count ? Math.round((e.done_task_count / e.task_count) * 100) : 0;
            return (
              <div key={e.id} className="card epic-card">
                <div className="card-header">
                  <div>
                    <h2>
                      <span className="epic-dot" style={{ background: e.color }} /> {e.name}{" "}
                      <code className="muted">{e.key}</code>
                    </h2>
                    {e.description && <p className="muted">{e.description}</p>}
                  </div>
                  <span className={`badge status-${e.status}`}>{e.status.replace(/_/g, " ")}</span>
                </div>
                <div className="progress" role="img" aria-label={`${pct}% complete`}>
                  <div className="progress-fill" style={{ width: `${pct}%`, background: e.color }} />
                </div>
                <p className="muted">
                  {e.done_task_count} of {e.task_count} tasks done
                  {e.total_points && <> · {trimPoints(e.total_points)} points total</>}
                </p>
              </div>
            );
          })}
        </div>
      )}

      {tab === "insights" && (
        <InsightsTab project={p} sprints={sprints.data ?? []} epics={epics.data ?? []} />
      )}

      {tab === "team" && (
        <TeamTab
          project={p}
          onChanged={() => {
            void queryClient.invalidateQueries({ queryKey: ["project", projectId] });
            refreshBoard();
          }}
        />
      )}

      {openTaskId && (
        <TaskDrawer
          taskId={openTaskId}
          project={p}
          epics={epics.data ?? []}
          sprints={sprints.data ?? []}
          onClose={() => setOpenTaskId(null)}
          onChanged={refreshBoard}
        />
      )}
    </div>
  );
}

function SprintsTab({
  projectId,
  sprints,
  loading,
  onChanged,
  onError,
}: {
  projectId: string;
  sprints: SprintStats[];
  loading: boolean;
  onChanged: () => void;
  onError: (message: string) => void;
}) {
  const [name, setName] = useState("");

  const create = useMutation({
    mutationFn: () => api.post(`/projects/${projectId}/sprints`, { name }),
    onSuccess: () => {
      setName("");
      onChanged();
    },
    onError: (e) => onError(e instanceof ApiError ? e.message : "Could not create the sprint."),
  });

  const start = useMutation({
    mutationFn: (id: string) => api.post(`/sprints/${id}/start`),
    onSuccess: onChanged,
    onError: (e) => onError(e instanceof ApiError ? e.message : "Could not start the sprint."),
  });

  const complete = useMutation({
    mutationFn: (vars: { id: string; moveTo: string | null }) =>
      api.post(`/sprints/${vars.id}/complete`, {
        move_unfinished_to_sprint_id: vars.moveTo,
      }),
    onSuccess: onChanged,
    onError: (e) => onError(e instanceof ApiError ? e.message : "Could not complete the sprint."),
  });

  const planned = sprints.filter((s) => s.status === "planned");

  return (
    <div className="stack">
      <Can permission="sprint:create" minScope="project">
        <form
          className="card inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate();
          }}
        >
          <input
            className="search"
            placeholder="Sprint name, e.g. Sprint 14"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-label="New sprint name"
          />
          <Button type="submit" loading={create.isPending} disabled={!name.trim()}>
            Add sprint
          </Button>
        </form>
      </Can>

      {loading && <Spinner />}
      {!loading && sprints.length === 0 && <EmptyState title="No sprints yet." />}

      {sprints.map((s) => {
        const pct = s.task_count ? Math.round((s.done_task_count / s.task_count) * 100) : 0;
        return (
          <div key={s.id} className="card">
            <div className="card-header">
              <div>
                <h2>{s.name}</h2>
                {s.goal && <p className="muted">{s.goal}</p>}
              </div>
              <div className="badges">
                <span className={`badge status-${s.status}`}>{s.status}</span>
              </div>
            </div>

            <div className="progress">
              <div className="progress-fill" style={{ width: `${pct}%` }} />
            </div>
            <p className="muted">
              {s.done_task_count} of {s.task_count} tasks done
              {s.total_points && <> · {trimPoints(s.total_points)} points</>}
              {s.committed_points !== null && (
                <> · committed {s.committed_points} points at start</>
              )}
            </p>

            <Can permission="sprint:manage" minScope="project">
              <div className="row-actions-left">
                {s.status === "planned" && (
                  <Button
                    variant="secondary"
                    onClick={() => start.mutate(s.id)}
                    loading={start.isPending}
                  >
                    Start sprint
                  </Button>
                )}
                {s.status === "active" && (
                  <>
                    <Button
                      variant="secondary"
                      onClick={() =>
                        complete.mutate({
                          id: s.id,
                          moveTo: planned.find((x) => x.id !== s.id)?.id ?? null,
                        })
                      }
                      loading={complete.isPending}
                    >
                      Complete sprint
                    </Button>
                    <span className="muted">
                      Unfinished work moves to{" "}
                      {planned.find((x) => x.id !== s.id)?.name ?? "the backlog"}.
                    </span>
                  </>
                )}
              </div>
            </Can>
          </div>
        );
      })}
    </div>
  );
}

/** Reposition a card locally so the board does not flicker while saving. */
function applyMove(board: BoardData, payload: MovePayload): BoardData {
  let moved: Task | undefined;
  const stripped = board.columns.map((column) => {
    const found = column.tasks.find((t) => t.id === payload.taskId);
    if (found) moved = found;
    return { ...column, tasks: column.tasks.filter((t) => t.id !== payload.taskId) };
  });
  if (!moved) return board;

  return {
    ...board,
    columns: stripped.map((column) => {
      if (column.state.id !== payload.stateId) {
        return { ...column, task_count: column.tasks.length };
      }
      const tasks = [...column.tasks];
      const index = payload.nextTaskId
        ? Math.max(
            0,
            tasks.findIndex((t) => t.id === payload.nextTaskId),
          )
        : tasks.length;
      tasks.splice(index === -1 ? tasks.length : index, 0, {
        ...moved!,
        state_id: payload.stateId,
      });
      return { ...column, tasks, task_count: tasks.length };
    }),
  };
}
