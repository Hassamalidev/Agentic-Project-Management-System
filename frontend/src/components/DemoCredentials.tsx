/**
 * The demo credentials panel on the sign-in page.
 *
 * Collapsed to a single line until asked for, because it is scaffolding for
 * someone evaluating the product, not part of signing in. Clicking a role fills
 * the form and submits, so trying a second role is one click rather than
 * copying two strings.
 *
 * It renders nothing at all unless the server says the demo organization
 * exists and this is not production — see `GET /auth/demo-accounts`. The client
 * never hard-codes the credentials, so a deployment without demo data simply
 * has no button, with no build flag to remember.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Icon } from "./Icon";

interface DemoAccount {
  email: string;
  full_name: string;
  job_title: string;
  role_slug: string;
  role_name: string;
  summary: string;
}

interface DemoAccountsResponse {
  enabled: boolean;
  organization: string | null;
  password: string | null;
  accounts: DemoAccount[];
}

export function DemoCredentials({
  onUse,
  busy = false,
}: {
  onUse: (email: string, password: string) => void;
  busy?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);

  const demo = useQuery({
    queryKey: ["demo-accounts"],
    queryFn: () =>
      api.get<DemoAccountsResponse>("/auth/demo-accounts", undefined, undefined),
    // The answer cannot change while the page is open, and a failure here is a
    // missing convenience rather than a broken sign-in page.
    staleTime: Infinity,
    retry: false,
  });

  if (!demo.data?.enabled || !demo.data.password) return null;
  const { accounts, password, organization } = demo.data;

  async function copy(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(label);
      window.setTimeout(() => setCopied(null), 1600);
    } catch {
      // Clipboard access needs a secure context and permission; if it is
      // refused the text is on screen to select by hand anyway.
    }
  }

  return (
    <div className={`demo-panel${open ? " is-open" : ""}`}>
      <button
        type="button"
        className="demo-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <Icon name="key" size={14} />
        <span>Use a demo account</span>
        <Icon name={open ? "chevron-down" : "chevron-right"} size={14} className="demo-caret" />
      </button>

      {open && (
        <div className="demo-body">
          <p className="demo-hint">
            Six roles in {organization ?? "the demo organization"}. Pick one to sign in —
            the same board looks different to each.
          </p>

          <ul className="demo-list">
            {accounts.map((account) => (
              <li key={account.email}>
                <button
                  type="button"
                  className="demo-account"
                  disabled={busy}
                  onClick={() => onUse(account.email, password)}
                  title={`Sign in as ${account.full_name}`}
                >
                  <span className={`demo-role role-${account.role_slug}`}>
                    {account.role_name}
                  </span>
                  <span className="demo-account-main">
                    <span className="demo-email">{account.email}</span>
                    <span className="demo-summary">{account.summary}</span>
                  </span>
                  <Icon name="chevron-right" size={13} />
                </button>
              </li>
            ))}
          </ul>

          <div className="demo-foot">
            <span className="muted">Password for all six</span>
            <button
              type="button"
              className="demo-copy"
              onClick={() => void copy(password, "password")}
              title="Copy to clipboard"
            >
              <code>{password}</code>
              <Icon name={copied === "password" ? "check" : "copy"} size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
