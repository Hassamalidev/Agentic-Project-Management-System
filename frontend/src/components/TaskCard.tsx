import type { Task } from "@/lib/pm-types";
import { TYPE_GLYPH, TYPE_LABEL } from "@/lib/pm-types";

export function TaskCard({
  task,
  onOpen,
  dragging = false,
  draggable = false,
}: {
  task: Task;
  onOpen?: (id: string) => void;
  dragging?: boolean;
  draggable?: boolean;
}) {
  const overdue =
    task.due_date && !task.completed_at && new Date(task.due_date) < new Date(new Date().toDateString());

  return (
    <article
      className={`task-card${dragging ? " is-dragging" : ""}${draggable ? " is-draggable" : ""}`}
      onClick={() => onOpen?.(task.id)}
      // Cards are interactive but the drag listeners already own pointer
      // events, so a real <button> would fight the sensor. Explicit keyboard
      // handling keeps it reachable.
      role={onOpen ? "button" : undefined}
      tabIndex={onOpen ? 0 : undefined}
      onKeyDown={(e) => {
        if (onOpen && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onOpen(task.id);
        }
      }}
    >
      <div className="task-card-head">
        <span className={`task-type type-${task.type}`} title={TYPE_LABEL[task.type]}>
          {TYPE_GLYPH[task.type]}
        </span>
        <span className="task-key">{task.key}</span>
        <span className={`prio prio-${task.priority}`} title={`Priority: ${task.priority}`}>
          {task.priority === "urgent" || task.priority === "high" ? "▲" : ""}
          {task.priority === "low" || task.priority === "lowest" ? "▼" : ""}
        </span>
        {task.is_blocked && (
          <span className="badge badge-denied" title={`Blocked by ${task.blocked_by_count} task(s)`}>
            blocked
          </span>
        )}
      </div>

      <p className="task-title">{task.title}</p>

      {task.labels.length > 0 && (
        <div className="task-labels">
          {task.labels.map((l) => (
            <span key={l.id} className="task-label" style={{ background: `${l.color}22`, color: l.color }}>
              {l.name}
            </span>
          ))}
        </div>
      )}

      <footer className="task-card-foot">
        <div className="task-meta">
          {task.story_points && <span className="points">{trimPoints(task.story_points)}</span>}
          {task.subtask_count > 0 && (
            <span className="muted" title="Subtasks completed">
              ☑ {task.done_subtask_count}/{task.subtask_count}
            </span>
          )}
          {task.due_date && (
            <span className={overdue ? "due overdue" : "due"} title="Due date">
              {new Date(task.due_date).toLocaleDateString(undefined, {
                month: "short",
                day: "numeric",
              })}
            </span>
          )}
        </div>
        <div className="avatars">
          {task.assignees.slice(0, 3).map((a) => (
            <span key={a.user_id} className="avatar" title={a.full_name}>
              {initials(a.full_name)}
            </span>
          ))}
          {task.assignees.length > 3 && (
            <span className="avatar more">+{task.assignees.length - 3}</span>
          )}
        </div>
      </footer>
    </article>
  );
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

/** "5.00" -> "5", "0.50" -> "0.5". The API returns Numeric as a string. */
export function trimPoints(value: string): string {
  const n = Number(value);
  return Number.isNaN(n) ? value : String(n);
}
