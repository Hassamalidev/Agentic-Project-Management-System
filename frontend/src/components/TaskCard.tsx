import { Avatar, trimPoints } from "./Avatar";
import { Icon, TASK_TYPE_ICON } from "./Icon";
import type { Task } from "@/lib/pm-types";
import { TYPE_LABEL } from "@/lib/pm-types";

// Re-exported so the many call sites that already import these from here keep
// working; the implementations live with the avatar.
export { initials } from "./Avatar";
export { trimPoints } from "./Avatar";

export function TaskCard({
  task,
  onOpen,
  dragging = false,
  draggable = false,
  locked = false,
}: {
  task: Task;
  onOpen?: (id: string) => void;
  dragging?: boolean;
  draggable?: boolean;
  /** Visible to this viewer but not movable by them. */
  locked?: boolean;
}) {
  const overdue =
    task.due_date &&
    !task.completed_at &&
    new Date(task.due_date) < new Date(new Date().toDateString());

  const classes = [
    "task-card",
    dragging ? "is-dragging" : "",
    draggable ? "is-draggable" : "",
    locked ? "is-locked" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <article
      className={classes}
      onClick={() => onOpen?.(task.id)}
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
          <Icon name={TASK_TYPE_ICON[task.type] ?? "task"} size={13} filled={task.type !== "task"} />
        </span>
        <span className="task-key">{task.key}</span>
        {(task.priority === "urgent" || task.priority === "high") && (
          <span className={`prio prio-${task.priority}`} title={`Priority: ${task.priority}`}>
            <Icon name="arrow-up" size={12} />
          </span>
        )}
        {(task.priority === "low" || task.priority === "lowest") && (
          <span className={`prio prio-${task.priority}`} title={`Priority: ${task.priority}`}>
            <Icon name="arrow-down" size={12} />
          </span>
        )}
        {task.is_blocked && (
          <span
            className="badge badge-denied"
            title={`Blocked by ${task.blocked_by_count} unfinished task(s)`}
          >
            <Icon name="blocked" size={11} />
            blocked
          </span>
        )}
      </div>

      <p className="task-title">{task.title}</p>

      {task.labels.length > 0 && (
        <div className="task-labels">
          {task.labels.map((l) => (
            <span
              key={l.id}
              className="task-label"
              style={{ "--label-color": l.color } as React.CSSProperties}
            >
              {l.name}
            </span>
          ))}
        </div>
      )}

      <footer className="task-card-foot">
        <div className="task-meta">
          {task.story_points && <span className="points">{trimPoints(task.story_points)}</span>}
          {task.subtask_count > 0 && (
            <span title="Subtasks completed" style={{ display: "inline-flex", gap: "0.2rem" }}>
              <Icon name="subtasks" size={12} />
              {task.done_subtask_count}/{task.subtask_count}
            </span>
          )}
          {task.due_date && (
            <span className={overdue ? "due overdue" : "due"} title="Due date">
              <Icon name="calendar" size={12} />
              {new Date(task.due_date).toLocaleDateString(undefined, {
                month: "short",
                day: "numeric",
              })}
            </span>
          )}
        </div>
        <div className="avatars">
          {task.assignees.slice(0, 3).map((a) => (
            <Avatar key={a.user_id} name={a.full_name} title={a.full_name} />
          ))}
          {task.assignees.length > 3 && (
            <span className="avatar more">+{task.assignees.length - 3}</span>
          )}
        </div>
      </footer>
    </article>
  );
}
