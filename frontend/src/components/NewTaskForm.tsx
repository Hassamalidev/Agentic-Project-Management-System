import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { ApiError, api } from "@/lib/api";
import { Button, Field, Notice } from "@/components/ui";
import type { EpicProgress, ProjectDetail, SprintStats, TaskDetail } from "@/lib/pm-types";

export function NewTaskForm({
  project,
  epics,
  sprints,
  onCreated,
  onError,
}: {
  project: ProjectDetail;
  epics: EpicProgress[];
  sprints: SprintStats[];
  onCreated: (task: TaskDetail) => void;
  onError: (message: string) => void;
}) {
  const [form, setForm] = useState({
    title: "",
    description: "",
    type: "task",
    priority: "medium",
    story_points: "",
    epic_id: "",
    sprint_id: "",
    assignee_id: "",
    due_date: "",
  });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const create = useMutation({
    mutationFn: () =>
      api.post<TaskDetail>("/tasks", {
        project_id: project.id,
        title: form.title,
        description: form.description || undefined,
        type: form.type,
        priority: form.priority,
        // Empty select means "not set", which the API expects as omitted
        // rather than an empty string.
        epic_id: form.epic_id || undefined,
        sprint_id: form.sprint_id || undefined,
        story_points: form.story_points ? Number(form.story_points) : undefined,
        due_date: form.due_date || undefined,
        assignee_ids: form.assignee_id ? [form.assignee_id] : [],
      }),
    onSuccess: onCreated,
    onError: (err) => {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors);
        if (Object.keys(err.fieldErrors).length === 0) onError(err.message);
      } else {
        onError("Could not create the task.");
      }
    },
  });

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setFieldErrors({});
    create.mutate();
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>New task</h2>
      {Object.keys(fieldErrors).length > 0 && (
        <Notice kind="error">Please correct the highlighted fields.</Notice>
      )}

      <Field
        label="Title"
        name="title"
        required
        value={form.title}
        onChange={set("title")}
        error={fieldErrors.title?.[0]}
        placeholder="Implement card capture"
      />
      <Field
        label="Description"
        name="description"
        value={form.description}
        onChange={set("description")}
      />

      <div className="form-row">
        <div className="field">
          <label htmlFor="task-type">Type</label>
          <select id="task-type" value={form.type} onChange={set("type")}>
            {["task", "bug", "story", "chore", "spike"].map((t) => (
              <option key={t} value={t}>
                {t[0].toUpperCase() + t.slice(1)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="task-priority">Priority</label>
          <select id="task-priority" value={form.priority} onChange={set("priority")}>
            {["urgent", "high", "medium", "low", "lowest"].map((p) => (
              <option key={p} value={p}>
                {p[0].toUpperCase() + p.slice(1)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="form-row">
        <div className="field">
          <label htmlFor="task-epic">Epic</label>
          <select id="task-epic" value={form.epic_id} onChange={set("epic_id")}>
            <option value="">No epic</option>
            {epics.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="task-sprint">Sprint</label>
          <select id="task-sprint" value={form.sprint_id} onChange={set("sprint_id")}>
            <option value="">Backlog</option>
            {sprints
              .filter((s) => s.status !== "completed")
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                  {s.status === "active" ? " (active)" : ""}
                </option>
              ))}
          </select>
        </div>
      </div>

      <div className="form-row">
        <div className="field">
          <label htmlFor="task-assignee">Assignee</label>
          <select id="task-assignee" value={form.assignee_id} onChange={set("assignee_id")}>
            <option value="">Unassigned</option>
            {project.members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.full_name}
              </option>
            ))}
          </select>
        </div>
        <Field
          label="Story points"
          name="story_points"
          type="number"
          min="0"
          step="0.5"
          value={form.story_points}
          onChange={set("story_points")}
          error={fieldErrors.story_points?.[0]}
        />
      </div>

      <Field
        label="Due date"
        name="due_date"
        type="date"
        value={form.due_date}
        onChange={set("due_date")}
        error={fieldErrors.due_date?.[0]}
      />

      <Button type="submit" loading={create.isPending} disabled={!form.title.trim()}>
        Create task
      </Button>
    </form>
  );
}
