import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import type { Scope } from "@/lib/types";

interface NavItem {
  to: string;
  label: string;
  /** Omitted for pages every signed-in user may open. */
  permission?: string;
  minScope?: Scope;
}

const NAV: NavItem[] = [
  { to: "/", label: "Overview" },
  { to: "/projects", label: "Projects", permission: "project:list", minScope: "project" },
  { to: "/people", label: "People", permission: "user:list", minScope: "organization" },
  { to: "/roles", label: "Roles", permission: "role:list", minScope: "organization" },
  { to: "/audit", label: "Audit log", permission: "audit_log:list", minScope: "organization" },
];

export default function Layout() {
  const { user, logout, can } = useAuth();

  // Nav items are filtered by the same permission map the server enforces, so a
  // Developer never sees a link that would answer 403. The pages themselves are
  // still wrapped in ProtectedRoute - this only removes the dead end.
  const visible = NAV.filter((item) => !item.permission || can(item.permission, item.minScope));

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">PM</span>
          <div>
            <strong>{user?.organization_name ?? "Platform"}</strong>
            <small className="muted">{user?.organization_slug ?? "super admin"}</small>
          </div>
        </div>

        <nav>
          {visible.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="who">
            <strong>{user?.full_name}</strong>
            <small className="muted">
              {user?.roles.map((r) => r.name).join(", ") || "no roles"}
            </small>
          </div>
          <button className="link-button" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </aside>

      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
