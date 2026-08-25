import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { api } from "@/lib/api";
import { Icon, type IconName } from "./Icon";
import { CommandPalette } from "./CommandPalette";
import { ThemeToggle } from "./ThemeToggle";
import { ShortcutsOverlay } from "./ShortcutsOverlay";
import { Avatar } from "./Avatar";
import type { Scope } from "@/lib/types";
import type { ProjectDetail } from "@/lib/pm-types";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  /** Omitted for pages every signed-in user may open. */
  permission?: string;
  minScope?: Scope;
}

const SECTIONS: { label: string; items: NavItem[] }[] = [
  {
    label: "Work",
    items: [
      { to: "/", label: "My work", icon: "inbox" },
      {
        to: "/projects",
        label: "Projects",
        icon: "projects",
        permission: "project:list",
        minScope: "project",
      },
    ],
  },
  {
    label: "Organization",
    items: [
      {
        to: "/people",
        label: "People",
        icon: "people",
        permission: "user:list",
        minScope: "organization",
      },
      {
        to: "/roles",
        label: "Roles",
        icon: "shield",
        permission: "role:list",
        minScope: "organization",
      },
      {
        to: "/audit",
        label: "Audit log",
        icon: "history",
        permission: "audit_log:list",
        minScope: "organization",
      },
    ],
  },
];

export default function Layout() {
  const { user, logout, can } = useAuth();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  // A board is a horizontal surface and wants the whole viewport; text-heavy
  // pages stay measured so lines do not run to 200 characters.
  const wide = /^\/projects\/[^/]+/.test(pathname);

  // Global bindings. Everything except Cmd-K is suppressed while the caret is
  // in a field, so typing "g" into a search box does not navigate away.
  useEffect(() => {
    // "g" then "w"/"p" — a leader key, the convention in tools like GitHub and
    // Linear. It expires so a stray "g" does not hijack the next keystroke.
    let leader: number | null = null;

    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);

      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen(true);
        return;
      }
      if (typing || event.metaKey || event.ctrlKey || event.altKey) return;

      const key = event.key;
      if (leader !== null) {
        window.clearTimeout(leader);
        leader = null;
        if (key === "w") {
          event.preventDefault();
          navigate("/");
          return;
        }
        if (key === "p") {
          event.preventDefault();
          navigate("/projects");
          return;
        }
      }

      if (key === "g") {
        leader = window.setTimeout(() => {
          leader = null;
        }, 1200);
      } else if (key === "/" && !paletteOpen) {
        event.preventDefault();
        setPaletteOpen(true);
      } else if (key === "?") {
        event.preventDefault();
        setShortcutsOpen((v) => !v);
      }
    };

    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (leader !== null) window.clearTimeout(leader);
    };
  }, [paletteOpen, navigate]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden>
            {(user?.organization_name ?? "PM").slice(0, 2).toUpperCase()}
          </span>
          <div style={{ minWidth: 0 }}>
            <strong>{user?.organization_name ?? "Platform"}</strong>
            <small>{user?.organization_slug ?? "super admin"}</small>
          </div>
        </div>

        <nav>
          {SECTIONS.map((section) => {
            // Sections whose every item is out of reach disappear entirely,
            // rather than leaving an empty heading behind.
            const visible = section.items.filter(
              (item) => !item.permission || can(item.permission, item.minScope),
            );
            if (visible.length === 0) return null;
            return (
              <div className="nav-group" key={section.label}>
                <span className="nav-group-label">{section.label}</span>
                {visible.map((item) => (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.to === "/"}
                    className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
                  >
                    <Icon name={item.icon} size={16} />
                    {item.label}
                  </NavLink>
                ))}
              </div>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <Link to="/access" className="nav-link">
            <Icon name="shield" size={16} />
            My access
          </Link>
          <Link to="/settings" className="nav-link">
            <Icon name="settings" size={16} />
            Account
          </Link>
          <div className="who">
            <Avatar name={user?.full_name ?? "?"} size="lg" />
            <div className="who-text">
              <strong>{user?.full_name}</strong>
              <small>{user?.roles.map((r) => r.name).join(", ") || "no roles"}</small>
            </div>
            <button
              className="icon-button"
              style={{ marginLeft: "auto" }}
              onClick={() => void logout()}
              title="Sign out"
              aria-label="Sign out"
            >
              <Icon name="logout" size={15} />
            </button>
          </div>
        </div>
      </aside>

      <div style={{ minWidth: 0 }}>
        <header className="topbar">
          <Breadcrumbs />
          <span className="topbar-spacer" />
          <button className="search-trigger" onClick={() => setPaletteOpen(true)}>
            <Icon name="search" size={15} />
            <span>Search…</span>
            <span className="kbd">⌘K</span>
          </button>
          <button
            className="icon-button"
            onClick={() => setShortcutsOpen(true)}
            title="Keyboard shortcuts (?)"
            aria-label="Keyboard shortcuts"
          >
            <Icon name="keyboard" size={16} />
          </button>
          <ThemeToggle />
        </header>

        <main className={wide ? "content wide" : "content"}>
          <Outlet />
        </main>
      </div>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
      <ShortcutsOverlay open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
    </div>
  );
}

/**
 * Breadcrumbs derived from the route. The project segment resolves its own
 * name from cache when it is already loaded, so navigating from the project
 * list shows the real title immediately instead of a UUID.
 */
function Breadcrumbs() {
  const location = useLocation();
  const { projectId } = useParams();

  const project = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.get<ProjectDetail>(`/projects/${projectId}`),
    enabled: Boolean(projectId),
    staleTime: 60_000,
  });

  const segments: { label: string; to?: string }[] = [];
  const path = location.pathname;

  if (path === "/") segments.push({ label: "My work" });
  else if (path.startsWith("/projects")) {
    segments.push({ label: "Projects", to: projectId ? "/projects" : undefined });
    if (projectId) segments.push({ label: project.data?.name ?? "…" });
  } else if (path.startsWith("/people")) segments.push({ label: "People" });
  else if (path.startsWith("/roles")) segments.push({ label: "Roles & permissions" });
  else if (path.startsWith("/audit")) segments.push({ label: "Audit log" });
  else if (path.startsWith("/access")) segments.push({ label: "My access" });
  else if (path.startsWith("/settings")) segments.push({ label: "Account" });

  return (
    <div className="crumbs">
      {segments.map((segment, index) => (
        <span key={segment.label} style={{ display: "contents" }}>
          {index > 0 && (
            <span className="sep" aria-hidden>
              <Icon name="chevron-right" size={13} />
            </span>
          )}
          {segment.to ? (
            <Link to={segment.to}>{segment.label}</Link>
          ) : (
            <span className="current">{segment.label}</span>
          )}
        </span>
      ))}
    </div>
  );
}
