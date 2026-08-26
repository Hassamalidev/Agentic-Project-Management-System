/** Audit trail browser. Read-only by design: the log has no write API. */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "@/lib/api";
import { EmptyState, Notice, Spinner } from "@/components/ui";
import type { AuditEntry, Page } from "@/lib/types";

const FAMILIES = [
  { label: "Everything", value: "" },
  { label: "Authentication", value: "auth." },
  { label: "Users", value: "user." },
  { label: "Roles", value: "role." },
  { label: "Organization", value: "organization." },
];

const PAGE_SIZE = 25;

export default function AuditLogPage() {
  const [family, setFamily] = useState("");
  const [offset, setOffset] = useState(0);

  const query = useQuery({
    queryKey: ["audit", family, offset],
    queryFn: () =>
      api.get<Page<AuditEntry>>("/audit-logs", {
        action_prefix: family || undefined,
        limit: PAGE_SIZE,
        offset,
      }),
  });

  const total = query.data?.total ?? 0;

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>Audit log</h1>
          <p className="muted">
            Every state-changing action, with actor and before/after state. Append-only:
            there is no endpoint that edits or deletes an entry.
          </p>
        </div>
      </header>

      <div className="card">
        <div className="card-header">
          <div className="tabs">
            {FAMILIES.map((f) => (
              <button
                key={f.value}
                className={family === f.value ? "tab active" : "tab"}
                onClick={() => {
                  setFamily(f.value);
                  setOffset(0);
                }}
              >
                {f.label}
              </button>
            ))}
          </div>
          <span className="muted">{total} entries</span>
        </div>

        {query.isLoading && <Spinner />}
        {query.isError && (
          <Notice kind="error">
            {query.error instanceof ApiError ? query.error.message : "Could not load the log."}
          </Notice>
        )}

        {query.data && query.data.items.length === 0 && (
          <EmptyState title="Nothing recorded for this filter yet." />
        )}

        {query.data && query.data.items.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Target</th>
                <th>Change</th>
              </tr>
            </thead>
            <tbody>
              {query.data.items.map((entry) => (
                <tr key={entry.id}>
                  <td className="nowrap muted">
                    {new Date(entry.created_at).toLocaleString()}
                  </td>
                  <td>
                    <code>{entry.action}</code>
                  </td>
                  <td>
                    {entry.actor_email ?? entry.actor_label}
                    {entry.ip_address && <div className="muted">{entry.ip_address}</div>}
                  </td>
                  <td className="muted">
                    {entry.resource_type}
                    {entry.resource_id && (
                      <div className="mono-sm">{entry.resource_id.slice(0, 8)}…</div>
                    )}
                  </td>
                  <td>
                    <Change before={entry.before} after={entry.after} context={entry.context} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {total > PAGE_SIZE && (
          <div className="pager">
            <button
              className="link-button"
              disabled={offset === 0}
              onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
            >
              Previous
            </button>
            <span className="muted">
              {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
            </span>
            <button
              className="link-button"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset((o) => o + PAGE_SIZE)}
            >
              Next
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function Change({
  before,
  after,
  context,
}: {
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  context: Record<string, unknown> | null;
}) {
  if (!before && !after) {
    return context ? <span className="muted mono-sm">{summarize(context)}</span> : <span className="dash">-</span>;
  }
  const keys = Array.from(new Set([...Object.keys(before ?? {}), ...Object.keys(after ?? {})]));
  return (
    <div className="diff">
      {keys.map((key) => (
        <div key={key} className="diff-row">
          <span className="diff-key">{key}</span>
          <span className="diff-before">{render(before?.[key])}</span>
          <span className="diff-arrow">→</span>
          <span className="diff-after">{render(after?.[key])}</span>
        </div>
      ))}
    </div>
  );
}

function render(value: unknown): string {
  if (value === undefined || value === null) return "-";
  if (Array.isArray(value)) return value.join(", ") || "-";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function summarize(context: Record<string, unknown>): string {
  return Object.entries(context)
    .map(([k, v]) => `${k}=${render(v)}`)
    .join("  ");
}
