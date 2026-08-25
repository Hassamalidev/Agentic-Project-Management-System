/** Types mirroring the backend's Pydantic schemas. */

/** Row-visibility qualifier attached to a permission grant. */
export type Scope = "none" | "own" | "assigned" | "project" | "organization" | "all";

/** Narrowest to widest. Mirrors SCOPE_RANK in app/permissions/registry.py. */
export const SCOPE_RANK: Record<Scope, number> = {
  none: 0,
  own: 1,
  assigned: 2,
  project: 3,
  organization: 4,
  all: 5,
};

export interface RoleSummary {
  id: string;
  slug: string;
  name: string;
}

export type UserStatus = "pending_invite" | "active" | "suspended" | "deactivated";

/** Everything the app needs to render for the signed-in principal. */
export interface UserContext {
  id: string;
  email: string;
  full_name: string;
  organization_id: string | null;
  organization_name: string | null;
  organization_slug: string | null;
  job_title: string | null;
  avatar_url: string | null;
  timezone: string;
  status: UserStatus;
  is_email_verified: boolean;
  roles: RoleSummary[];
  /**
   * Flat map of "resource:action" -> scope. Sent purely so the UI can avoid
   * offering controls that would be refused. It is never the enforcement
   * point: the server re-checks every request against the database.
   */
  permissions: Record<string, Scope>;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  expires_in: number;
  user: UserContext;
}

export interface AppUser {
  id: string;
  organization_id: string | null;
  email: string;
  full_name: string;
  job_title: string | null;
  avatar_url: string | null;
  timezone: string;
  status: UserStatus;
  is_email_verified: boolean;
  last_login_at: string | null;
  created_at: string;
  roles: RoleSummary[];
}

export interface Grant {
  permission: string;
  scope: Scope;
}

export interface Role {
  id: string;
  organization_id: string | null;
  slug: string;
  name: string;
  description: string | null;
  is_system: boolean;
  is_platform_role: boolean;
  created_at: string;
  grants: Grant[];
}

export interface PermissionMatrixRow {
  permission: string;
  resource: string;
  action: string;
  scopes_by_role: Record<string, Scope>;
}

export interface AuditEntry {
  id: string;
  organization_id: string | null;
  actor_user_id: string | null;
  actor_email: string | null;
  actor_label: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  context: Record<string, unknown> | null;
  ip_address: string | null;
  request_id: string | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
  };
  request_id: string | null;
}
