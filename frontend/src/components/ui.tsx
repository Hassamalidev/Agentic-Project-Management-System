/** Small presentational primitives shared across pages. */

import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export function Button({
  variant = "primary",
  size,
  loading = false,
  icon,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm";
  loading?: boolean;
  icon?: IconName;
}) {
  const classes = ["btn", `btn-${variant}`, size === "sm" ? "btn-sm" : ""]
    .filter(Boolean)
    .join(" ");
  return (
    <button className={classes} disabled={loading || rest.disabled} {...rest}>
      {loading ? (
        <span className="spinner spinner-sm" />
      ) : (
        icon && <Icon name={icon} size={15} />
      )}
      {children}
    </button>
  );
}

export function Field({
  label,
  error,
  hint,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & {
  label: string;
  error?: string;
  hint?: string;
}) {
  const id = rest.id ?? rest.name;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} aria-invalid={Boolean(error)} {...rest} />
      {hint && !error && <small className="muted">{hint}</small>}
      {error && (
        <small className="error" role="alert">
          {error}
        </small>
      )}
    </div>
  );
}

const NOTICE_ICON: Record<string, IconName> = {
  info: "info",
  success: "check",
  warning: "alert",
  error: "alert",
};

export function Notice({
  kind = "info",
  title,
  children,
}: {
  kind?: "info" | "success" | "error" | "warning";
  title?: string;
  children: ReactNode;
}) {
  return (
    <div className={`notice notice-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <Icon name={NOTICE_ICON[kind]} size={15} />
      <div>
        {title && <strong>{title}</strong>}
        <div>{children}</div>
      </div>
    </div>
  );
}

export function ScopeBadge({ scope }: { scope: string }) {
  return <span className={`badge scope-${scope}`}>{scope}</span>;
}

export function Spinner() {
  return <div className="spinner" aria-label="Loading" />;
}

export function EmptyState({
  title,
  icon = "inbox",
  children,
}: {
  title: string;
  icon?: IconName;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <Icon name={icon} size={26} />
      <p className="empty-title">{title}</p>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}
