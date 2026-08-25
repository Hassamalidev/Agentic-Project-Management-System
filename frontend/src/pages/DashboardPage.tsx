/**
 * Landing page. Doubles as the role-check surface asked for in Phase 1: it
 * shows exactly what the signed-in principal may do, resolved server-side, and
 * lets you probe an endpoint the current role should be refused.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { ApiError, api } from "@/lib/api";
import { Button, Notice, ScopeBadge } from "@/components/ui";
import type { Page, AppUser } from "@/lib/types";

interface ProbeResult {
  label: string;
  path: string;
  status: number;
  code: string;
  message: string;
  allowed: boolean;
}

const PROBES: { label: string; path: string; permission: string }[] = [
  { label: "List users", path: "/users?limit=1", permission: "user:list" },
  { label: "Read audit log", path: "/audit-logs?limit=1", permission: "audit_log:list" },
  { label: "List roles", path: "/roles", permission: "role:list" },
  { label: "Read organization", path: "/organization", permission: "organization:read" },
  { label: "Permission vocabulary", path: "/roles/permissions", permission: "permission:list" },
];

export default function DashboardPage() {
  const { user, scopeFor } = useAuth();
  const [probes, setProbes] = useState<ProbeResult[]>([]);
  const [probing, setProbing] = useState(false);

  const { data: directory } = useQuery({
    queryKey: ["users", "count"],
    queryFn: () => api.get<Page<AppUser>>("/users", { limit: 1 }),
    // Only ask if the role can; otherwise this would be a guaranteed 403.
    enabled: scopeFor("user:list") !== "none",
    retry: false,
  });

  async function runProbes() {
    setProbing(true);
    const results: ProbeResult[] = [];
    for (const probe of PROBES) {
      try {
        await api.get(probe.path);
        results.push({
          label: probe.label,
          path: probe.path,
          status: 200,
          code: "ok",
          message: "Allowed",
          allowed: true,
        });
      } catch (err) {
        const apiErr = err instanceof ApiError ? err : null;
        results.push({
          label: probe.label,
          path: probe.path,
          status: apiErr?.status ?? 0,
          code: apiErr?.code ?? "network_error",
          message: apiErr?.message ?? "Request failed",
          allowed: false,
        });
      }
    }
    setProbes(results);
    setProbing(false);
  }

  if (!user) return null;

  const grants = Object.entries(user.permissions).sort(([a], [b]) => a.localeCompare(b));
  const byResource = grants.reduce<Record<string, [string, string][]>>((acc, [key, scope]) => {
    const resource = key.split(":")[0];
    (acc[resource] ??= []).push([key.split(":")[1], scope]);
    return acc;
  }, {});

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>{user.organization_name ?? "Platform"}</h1>
          <p className="muted">
            Signed in as {user.full_name} &middot;{" "}
            {user.roles.map((r) => r.name).join(", ") || "no roles"}
          </p>
        </div>
      </header>

      {!user.is_email_verified && (
        <Notice kind="warning" title="Email not verified">
          Some actions, such as inviting teammates, stay locked until you confirm your
          address. Check your inbox for the verification link.
        </Notice>
      )}

      <div className="grid-3">
        <div className="card stat">
          <span className="stat-label">Roles held</span>
          <span className="stat-value">{user.roles.length}</span>
          <span className="muted">{user.roles.map((r) => r.slug).join(", ") || "—"}</span>
        </div>
        <div className="card stat">
          <span className="stat-label">Effective permissions</span>
          <span className="stat-value">{grants.length}</span>
          <span className="muted">resolved from the database each request</span>
        </div>
        <div className="card stat">
          <span className="stat-label">People in organization</span>
          <span className="stat-value">
            {directory ? directory.total : scopeFor("user:list") === "none" ? "—" : "…"}
          </span>
          <span className="muted">
            {scopeFor("user:list") === "none" ? "not visible to your role" : "including you"}
          </span>
        </div>
      </div>

      <section className="card">
        <div className="card-header">
          <div>
            <h2>Live permission check</h2>
            <p className="muted">
              Calls each endpoint for real. What you see here is what the server decided,
              not what the interface guessed.
            </p>
          </div>
          <Button variant="secondary" onClick={runProbes} loading={probing}>
            Run check
          </Button>
        </div>

        {probes.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Endpoint</th>
                <th>Needs</th>
                <th>Result</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {probes.map((probe, i) => (
                <tr key={probe.path}>
                  <td>
                    <code>{probe.path}</code>
                  </td>
                  <td>
                    <code>{PROBES[i].permission}</code>
                  </td>
                  <td>
                    <span className={`badge ${probe.allowed ? "badge-ok" : "badge-denied"}`}>
                      {probe.status} {probe.allowed ? "allowed" : "denied"}
                    </span>
                  </td>
                  <td className="muted">{probe.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card">
        <h2>What your roles grant</h2>
        <p className="muted">
          Scope answers &ldquo;over which rows?&rdquo; &mdash; <code>organization</code> is
          everything in this tenant, <code>project</code> is projects you belong to,{" "}
          <code>assigned</code> is rows assigned to you, <code>own</code> is your own record.
        </p>
        <div className="grant-grid">
          {Object.entries(byResource).map(([resource, actions]) => (
            <div key={resource} className="grant-card">
              <h3>{resource.replace(/_/g, " ")}</h3>
              <ul>
                {actions.map(([action, scope]) => (
                  <li key={action}>
                    <span>{action}</span>
                    <ScopeBadge scope={scope} />
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        {grants.length === 0 && (
          <Notice kind="warning">
            This account holds no permissions. An administrator needs to assign it a role.
          </Notice>
        )}
      </section>
    </div>
  );
}
