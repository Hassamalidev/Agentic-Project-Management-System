/**
 * Light / dark / system.
 *
 * Light is the default. Following the OS was the first pass, and it meant a
 * visitor whose machine happens to be dark met a dark product without ever
 * asking for one; which ground the app opens on is a decision worth making.
 *
 * "System" survives as a real third state rather than a synonym for light: it
 * stamps `data-theme="system"`, which is the one value the token sheet lets
 * `prefers-color-scheme` speak for, so the app follows the OS as it changes
 * through the day. Light and dark stamp themselves and win outright.
 *
 * The choice is a per-browser convenience, so localStorage is the right home
 * for it, wrapped, because a private window or blocked site data makes the
 * accessor itself throw.
 */

import { useEffect, useState } from "react";
import { Icon, type IconName } from "./Icon";

type Theme = "system" | "light" | "dark";

// Versioned, and the bump is load-bearing. The old key was written on every
// mount, so a browser that had merely *visited* while the default was "system"
// had "system" stored, and would have gone on opening dark after the default
// changed. Ignoring the old key once lets the new default actually reach the
// people it was changed for; anyone who then picks a theme is stored under the
// new key and is never overridden again.
const STORAGE_KEY = "pm.theme.v2";
// Cycles from the default outward: light -> dark -> follow the OS.
const ORDER: Theme[] = ["light", "dark", "system"];
const ICONS: Record<Theme, IconName> = { system: "monitor", light: "sun", dark: "moon" };
const LABELS: Record<Theme, string> = {
  system: "Match system",
  light: "Light",
  dark: "Dark",
};

function read(): Theme {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark" || stored === "system") return stored;
  } catch {
    /* private window, or site data blocked */
  }
  return "light";
}

function apply(theme: Theme): void {
  // All three states are stamped, "system" included. Leaving the attribute off
  // for "system" would make following the OS the *stylesheet's* default, which
  // is the thing light being the default is supposed to replace.
  document.documentElement.setAttribute("data-theme", theme);
}

/** Applied before first paint in index.html; this keeps React in step. */
export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(read);

  useEffect(() => {
    apply(theme);
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      /* nothing to do; the choice simply will not survive a reload */
    }
  }, [theme]);

  const next = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length];

  return (
    <button
      className="icon-button"
      onClick={() => setTheme(next)}
      title={`Appearance: ${LABELS[theme]}. Click for ${LABELS[next].toLowerCase()}.`}
      aria-label={`Appearance: ${LABELS[theme]}. Switch to ${LABELS[next]}.`}
    >
      <Icon name={ICONS[theme]} size={16} />
    </button>
  );
}
