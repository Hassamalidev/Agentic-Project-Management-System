/** Project list and creation. */

import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { Can } from "@/auth/Can";
import { ApiError, api } from "@/lib/api";
import { Button, EmptyState, Field, Notice, Spinner } from "@/components/ui";
import type { Page } from "@/lib/types";
import type { Project, ProjectDetail } from "@/lib/pm-types";

export default function ProjectsPage() {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);

  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => api.get<Page<Project>>("/projects", { limit: 100 }),
  });

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>Projects</h1>
          <p className="muted">
            {can("project:list", "organization")
              ? "Every project in your organization."
              : "The projects you are a member of."}
          </p>
        </div>
        <Can permission="project:create" minScope="organization">
          <Button onClick={() => setCreating((v) => !v)}>
            {creating ? "Cancel" : "New project"}
          </Button>
        </Can>
      </header>

      {banner && (
        <Notice kind="success">
          {banner}{" "}
          <button className="link-button" onClick={() => setBanner(null)}>
            dismiss
          </button>
        </Notice>
      )}

      {creating && (
        <CreateProjectForm
          onDone={(project) => {
            setCreating(false);
            setBanner(`Created ${project.key} — ${project.name}.`);
            void queryClient.invalidateQueries({ queryKey: ["projects"] });
          }}
        />
      )}

      {projects.isLoading && <Spinner />}
      {projects.isError && (
        <Notice kind="error">
          {projects.error instanceof ApiError
            ? projects.error.message
            : "Could not load projects."}
        </Notice>
      )}

      {projects.data && projects.data.items.length === 0 && (
        <EmptyState title="No projects yet.">
          {can("project:create", "organization")
            ? "Create one to get started."
            : "You will see projects here once someone adds you to one."}
        </EmptyState>
      )}

      <div className="project-grid">
        {projects.data?.items.map((project) => (
          <Link key={project.id} to={`/projects/${project.id}`} className="project-card card">
            <div className="project-card-head">
              <span className="project-key" style={{ background: project.color }}>
                {project.key}
              </span>
              <span className={`badge status-${project.status}`}>
                {project.status.replace(/_/g, " ")}
              </span>
            </div>
            <h2>{project.name}</h2>
            {project.description && <p className="muted clamp-2">{project.description}</p>}
            <div className="project-card-foot muted">
              {project.client_name && <span>Client: {project.client_name}</span>}
              {project.target_date && (
                <span>Target {new Date(project.target_date).toLocaleDateString()}</span>
              )}
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

function CreateProjectForm({ onDone }: { onDone: (project: ProjectDetail) => void }) {
  const [form, setForm] = useState({ name: "", key: "", description: "", client_name: "" });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () =>
      api.post<ProjectDetail>("/projects", {
        name: form.name,
        // Blank means "derive it from the name" server-side.
        key: form.key.trim() ? form.key.trim().toUpperCase() : undefined,
        description: form.description || undefined,
        client_name: form.client_name || undefined,
      }),
    onSuccess: onDone,
    onError: (err) => {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors);
        if (Object.keys(err.fieldErrors).length === 0) setError(err.message);
      } else {
        setError("Could not create the project.");
      }
    },
  });

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setFieldErrors({});
    setError(null);
    create.mutate();
  }

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>New project</h2>
      <p className="muted">
        A default board (Backlog → To Do → In Progress → In Review → Done) is created with it.
        You are added as a member automatically.
      </p>
      {error && <Notice kind="error">{error}</Notice>}
      <div className="form-row">
        <Field
          label="Name"
          name="name"
          required
          value={form.name}
          onChange={set("name")}
          error={fieldErrors.name?.[0]}
          placeholder="Payments Platform"
        />
        <Field
          label="Key"
          name="key"
          value={form.key}
          onChange={set("key")}
          error={fieldErrors.key?.[0]}
          placeholder="PAY"
          hint="Used in task keys (PAY-1). Derived from the name if left blank."
        />
      </div>
      <div className="form-row">
        <Field
          label="Description"
          name="description"
          value={form.description}
          onChange={set("description")}
        />
        <Field
          label="Client (optional)"
          name="client_name"
          value={form.client_name}
          onChange={set("client_name")}
        />
      </div>
      <Button type="submit" loading={create.isPending}>
        Create project
      </Button>
    </form>
  );
}
