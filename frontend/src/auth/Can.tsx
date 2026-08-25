/**
 * Permission-aware rendering.
 *
 * Hiding a control the server would refuse is a courtesy, not a control. Every
 * route behind these components is independently enforced in FastAPI, so
 * bypassing this in devtools reveals a button that returns 403.
 */

import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";
import type { Scope } from "@/lib/types";

interface CanProps {
  /** A "resource:action" key, e.g. "user:create". */
  permission: string;
  /** Narrowest scope that still counts as permitted. Defaults to "own". */
  minScope?: Scope;
  children: ReactNode;
  /** Rendered instead when the permission is absent. */
  fallback?: ReactNode;
}

export function Can({ permission, minScope = "own", children, fallback = null }: CanProps) {
  const { can } = useAuth();
  return <>{can(permission, minScope) ? children : fallback}</>;
}

interface ProtectedRouteProps {
  children: ReactNode;
  /** Optional permission gate on top of "must be signed in". */
  permission?: string;
  minScope?: Scope;
}

export function ProtectedRoute({ children, permission, minScope = "own" }: ProtectedRouteProps) {
  const { user, loading, can } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="centered-page">
        <div className="spinner" aria-label="Loading" />
      </div>
    );
  }

  if (!user) {
    // Remember where they were headed so login can send them back.
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  if (permission && !can(permission, minScope)) {
    return (
      <div className="card notice notice-error">
        <h2>Not available to your role</h2>
        <p>
          This page needs the <code>{permission}</code> permission
          {minScope !== "own" && <> at <code>{minScope}</code> scope or wider</>}. Your
          roles ({user.roles.map((r) => r.name).join(", ") || "none"}) do not include it.
        </p>
        <p className="muted">
          Ask an administrator to grant it, or to assign you a role that has it.
        </p>
      </div>
    );
  }

  return <>{children}</>;
}

/** Redirects away from the auth pages when a session already exists. */
export function PublicOnlyRoute({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="centered-page">
        <div className="spinner" aria-label="Loading" />
      </div>
    );
  }
  return user ? <Navigate to="/" replace /> : <>{children}</>;
}
