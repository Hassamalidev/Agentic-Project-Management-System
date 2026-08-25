/**
 * Command palette (Cmd/Ctrl-K).
 *
 * Search runs against the API, not a client-side cache, so results respect the
 * caller's scope for free: a Developer searching finds tasks on their projects
 * and nothing else, because `GET /tasks?search=` is already scope-filtered
 * server-side. There is no separate search index to keep in step with
 * permissions — which is the usual way search leaks data in a tenanted app.
 *
 * Queries are debounced and aborted on each keystroke: on a cold free-tier
 * backend an un-debounced palette would queue a request per character.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { api } from "@/lib/api";
import { Icon, TASK_TYPE_ICON, type IconName } from "./Icon";
import type { Page } from "@/lib/types";
import type { Project, Task } from "@/lib/pm-types";

interface Entry {
  id: string;
  group: string;
  icon: IconName;
  key?: string;
  title: string;
  hint?: string;
  run: () => void;
}

const DEBOUNCE_MS = 180;

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const { can, logout } = useAuth();
  const [query, setQuery] = useState("");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [active, setActive] = useState(0);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const go = useCallback(
    (to: string) => {
      onClose();
      navigate(to);
    },
    [navigate, onClose],
  );

  // Static destinations, filtered by the same permissions the nav uses.
  const commands = useMemo<Entry[]>(() => {
    const items: Entry[] = [
      { id: "nav-work", group: "Go to", icon: "inbox", title: "My work", run: () => go("/") },
    ];
    if (can("project:list", "project"))
      items.push({
        id: "nav-projects",
        group: "Go to",
        icon: "projects",
        title: "Projects",
        run: () => go("/projects"),
      });
    if (can("user:list", "organization"))
      items.push({
        id: "nav-people",
        group: "Go to",
        icon: "people",
        title: "People",
        run: () => go("/people"),
      });
    if (can("role:list", "organization"))
      items.push({
        id: "nav-roles",
        group: "Go to",
        icon: "shield",
        title: "Roles & permissions",
        run: () => go("/roles"),
      });
    if (can("audit_log:list", "organization"))
      items.push({
        id: "nav-audit",
        group: "Go to",
        icon: "history",
        title: "Audit log",
        run: () => go("/audit"),
      });
    items.push({
      id: "nav-access",
      group: "Go to",
      icon: "shield",
      title: "My access",
      hint: "what your role allows",
      run: () => go("/access"),
    });
    items.push({
      id: "nav-settings",
      group: "Go to",
      icon: "settings",
      title: "Account settings",
      hint: "profile and password",
      run: () => go("/settings"),
    });
    items.push({
      id: "sign-out",
      group: "Account",
      icon: "logout",
      title: "Sign out",
      run: () => {
        onClose();
        void logout();
      },
    });
    return items;
  }, [can, go, logout, onClose]);

  useEffect(() => {
    if (!open) {
      setQuery("");
      setTasks([]);
      setProjects([]);
      setActive(0);
    } else {
      // Focus after the frame the dialog mounts in, or the caret lands nowhere.
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const term = query.trim();
    if (term.length < 2) {
      setTasks([]);
      setProjects([]);
      setBusy(false);
      return;
    }

    const controller = new AbortController();
    setBusy(true);
    const timer = window.setTimeout(async () => {
      try {
        const [taskPage, projectPage] = await Promise.all([
          api.get<Page<Task>>("/tasks", { search: term, limit: 6 }, controller.signal),
          can("project:list", "project")
            ? api.get<Page<Project>>("/projects", { search: term, limit: 4 }, controller.signal)
            : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 } as Page<Project>),
        ]);
        if (controller.signal.aborted) return;
        setTasks(taskPage.items);
        setProjects(projectPage.items);
        setActive(0);
      } catch {
        // An abort or a failed search should not blow up the overlay; the
        // person simply sees no results and can refine the query.
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }, DEBOUNCE_MS);

    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [query, open, can]);

  const entries = useMemo<Entry[]>(() => {
    const term = query.trim().toLowerCase();
    const matched = term
      ? commands.filter((c) => c.title.toLowerCase().includes(term))
      : commands;

    return [
      ...projects.map<Entry>((p) => ({
        id: `project-${p.id}`,
        group: "Projects",
        icon: "projects",
        key: p.key,
        title: p.name,
        run: () => go(`/projects/${p.id}`),
      })),
      ...tasks.map<Entry>((t) => ({
        id: `task-${t.id}`,
        group: "Tasks",
        icon: TASK_TYPE_ICON[t.type] ?? "task",
        key: t.key,
        title: t.title,
        hint: t.state_slug.replace(/_/g, " "),
        run: () => go(`/projects/${t.project_id}?task=${t.id}`),
      })),
      ...matched,
    ];
  }, [projects, tasks, commands, query, go]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        setActive((i) => (entries.length ? (i + 1) % entries.length : 0));
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setActive((i) => (entries.length ? (i - 1 + entries.length) % entries.length : 0));
      } else if (event.key === "Enter") {
        event.preventDefault();
        entries[active]?.run();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, entries, active, onClose]);

  if (!open) return null;

  let lastGroup = "";

  return (
    <div
      className="palette-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="palette" role="dialog" aria-modal="true" aria-label="Search and commands">
        <div className="palette-input">
          <Icon name="search" size={17} />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search tasks and projects, or jump to a page…"
            aria-label="Search"
            autoComplete="off"
            spellCheck={false}
          />
          {busy && <span className="spinner spinner-sm" />}
        </div>

        <div className="palette-results">
          {entries.length === 0 && (
            <p className="palette-empty">
              {query.trim().length < 2
                ? "Type at least two characters to search."
                : `Nothing matches “${query.trim()}”.`}
            </p>
          )}
          {entries.map((entry, index) => {
            const heading = entry.group !== lastGroup ? entry.group : null;
            lastGroup = entry.group;
            return (
              <div key={entry.id}>
                {heading && <div className="palette-section">{heading}</div>}
                <button
                  className={`palette-item${index === active ? " active" : ""}`}
                  onMouseEnter={() => setActive(index)}
                  onClick={entry.run}
                >
                  <Icon name={entry.icon} size={15} />
                  {entry.key && <span className="palette-key">{entry.key}</span>}
                  <span className="palette-item-title">{entry.title}</span>
                  {entry.hint && <span className="muted">{entry.hint}</span>}
                </button>
              </div>
            );
          })}
        </div>

        <div className="palette-foot">
          <span>
            <span className="kbd">↑↓</span> navigate
          </span>
          <span>
            <span className="kbd">↵</span> open
          </span>
          <span>
            <span className="kbd">esc</span> close
          </span>
        </div>
      </div>
    </div>
  );
}
