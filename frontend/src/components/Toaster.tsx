/**
 * Toasts.
 *
 * Replaces the inline "banner" that every page was growing its own copy of.
 * Those pushed the layout around on every save and had to be dismissed by hand;
 * a toast confirms and gets out of the way.
 *
 * Errors do not auto-dismiss — if something failed, the person needs time to
 * read why, and losing the message after four seconds is how a failure turns
 * into a mystery.
 */

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Icon, type IconName } from "./Icon";

type ToastKind = "success" | "error" | "info";

interface Toast {
  id: number;
  kind: ToastKind;
  title: string;
  detail?: string;
}

interface ToastApi {
  success: (title: string, detail?: string) => void;
  error: (title: string, detail?: string) => void;
  info: (title: string, detail?: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

const ICONS: Record<ToastKind, IconName> = {
  success: "check",
  error: "alert",
  info: "info",
};

const DISMISS_AFTER: Record<ToastKind, number | null> = {
  success: 3800,
  info: 5000,
  error: null,
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((t) => t.id !== id));
  }, []);

  const push = useCallback(
    (kind: ToastKind, title: string, detail?: string) => {
      const id = nextId.current++;
      setToasts((current) => {
        // Cap the stack so a loop of failures cannot bury the page.
        const next = [...current, { id, kind, title, detail }];
        return next.slice(-4);
      });
      const ttl = DISMISS_AFTER[kind];
      if (ttl !== null) window.setTimeout(() => dismiss(id), ttl);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      success: (title, detail) => push("success", title, detail),
      error: (title, detail) => push("error", title, detail),
      info: (title, detail) => push("info", title, detail),
    }),
    [push],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toast-region" role="region" aria-label="Notifications">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className={`toast toast-${toast.kind}`}
            role={toast.kind === "error" ? "alert" : "status"}
          >
            <Icon name={ICONS[toast.kind]} size={16} />
            <div className="toast-body">
              <strong>{toast.title}</strong>
              {toast.detail && <span className="muted">{toast.detail}</span>}
            </div>
            <button
              className="toast-close"
              onClick={() => dismiss(toast.id)}
              aria-label="Dismiss"
            >
              <Icon name="x" size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside a <ToastProvider>.");
  return ctx;
}
