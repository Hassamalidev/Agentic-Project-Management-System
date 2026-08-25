/**
 * Roles and the permission matrix.
 *
 * The matrix view is the design artifact from Phase 1 made browsable: every
 * permission the system knows about, and the scope each built-in role holds it
 * at. The role list below it is what is actually in the database, so drift
 * between the two is visible rather than theoretical.
 */

import { Fragment, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { ApiError, api } from "@/lib/api";
import { EmptyState, Notice, ScopeBadge, Spinner } from "@/components/ui";
import type { Page, PermissionMatrixRow, Role } from "@/lib/types";

const ROLE_ORDER = ["super_admin", "admin", "hr", "project_manager", "developer", "client"];

export default function RolesPage() {
  const { can } = useAuth();
  const [filter, setFilter] = useState("");
  const [tab, setTab] = useState<"matrix" | "roles">("matrix");

  const matrix = useQuery({
    queryKey: ["permission-matrix"],
    queryFn: () => api.get<PermissionMatrixRow[]>("/roles/matrix"),
    enabled: can("permission:read", "organization"),
  });

  const roles = useQuery({
    queryKey: ["roles"],
    queryFn: () => api.get<Page<Role>>("/roles"),
    enabled: can("role:list", "organization"),
  });

  const rows = useMemo(() => {
    const all = matrix.data ?? [];
    if (!filter.trim()) return all;
    const needle = filter.toLowerCase();
    return all.filter((r) => r.permission.toLowerCase().includes(needle));
  }, [matrix.data, filter]);

  const grouped = useMemo(() => {
    return rows.reduce<Record<string, PermissionMatrixRow[]>>((acc, row) => {
      (acc[row.resource] ??= []).push(row);
      return acc;
    }, {});
  }, [rows]);

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>Roles &amp; permissions</h1>
          <p className="muted">
            A permission is <code>resource:action</code>. A grant adds a scope, which is
            what lets one permission mean different things to different roles.
          </p>
        </div>
      </header>

      <div className="tabs">
        <button className={tab === "matrix" ? "tab active" : "tab"} onClick={() => setTab("matrix")}>
          Permission matrix
        </button>
        <button className={tab === "roles" ? "tab active" : "tab"} onClick={() => setTab("roles")}>
          Roles in this organization
        </button>
      </div>

      {tab === "matrix" && (
        <div className="card">
          <div className="card-header">
            <input
              className="search"
              placeholder="Filter permissions, e.g. task or :update"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              aria-label="Filter permissions"
            />
            <span className="muted">{rows.length} permissions</span>
          </div>

          {matrix.isLoading && <Spinner />}
          {matrix.isError && (
            <Notice kind="error">
              {matrix.error instanceof ApiError
                ? matrix.error.message
                : "Could not load the matrix."}
            </Notice>
          )}

          {matrix.data && rows.length === 0 && <EmptyState title="No permission matches." />}

          {rows.length > 0 && (
            <div className="table-scroll">
              <table className="table matrix">
                <thead>
                  <tr>
                    <th>Permission</th>
                    {ROLE_ORDER.map((slug) => (
                      <th key={slug}>{slug.replace(/_/g, " ")}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(grouped).map(([resource, items]) => (
                    // A keyed Fragment, because each group emits a header row
                    // plus N permission rows and React needs one key per group.
                    <Fragment key={resource}>
                      <tr className="group-row">
                        <td colSpan={ROLE_ORDER.length + 1}>{resource.replace(/_/g, " ")}</td>
                      </tr>
                      {items.map((row) => (
                        <tr key={row.permission}>
                          <td>
                            <code>{row.action}</code>
                          </td>
                          {ROLE_ORDER.map((slug) => {
                            const scope = row.scopes_by_role[slug];
                            return (
                              <td key={slug}>
                                {scope ? <ScopeBadge scope={scope} /> : <span className="dash">—</span>}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === "roles" && (
        <div className="stack">
          {roles.isLoading && <Spinner />}
          {roles.isError && (
            <Notice kind="error">
              {roles.error instanceof ApiError ? roles.error.message : "Could not load roles."}
            </Notice>
          )}
          {roles.data?.items.map((role) => (
            <div key={role.id} className="card">
              <div className="card-header">
                <div>
                  <h2>
                    {role.name} <code className="muted">{role.slug}</code>
                  </h2>
                  <p className="muted">{role.description}</p>
                </div>
                <div className="badges">
                  {role.is_system && <span className="badge badge-muted">built-in</span>}
                  {role.is_platform_role && <span className="badge badge-warn">platform</span>}
                  {!role.organization_id && <span className="badge badge-muted">shared</span>}
                </div>
              </div>
              <details>
                <summary>{role.grants.length} grants</summary>
                <div className="chip-list">
                  {role.grants.map((g) => (
                    <span key={g.permission} className="chip">
                      <code>{g.permission}</code>
                      <ScopeBadge scope={g.scope} />
                    </span>
                  ))}
                </div>
              </details>
            </div>
          ))}
          <Notice kind="info" title="Custom roles">
            Built-in roles are shared across every organization on this deployment, so they
            cannot be edited. Creating a custom role is an API call
            (<code>POST /api/v1/roles</code>) that takes effect on the next request, with no
            deploy. A role editor UI is Phase 3 work.
          </Notice>
        </div>
      )}
    </div>
  );
}
