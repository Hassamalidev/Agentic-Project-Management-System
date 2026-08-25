/**
 * Light / dark / system.
 *
 * "System" is the default and is a real third state, not a synonym for light:
 * it stamps nothing on the root element and lets `prefers-color-scheme` decide,
 * so the app follows the OS as it changes through the day. Choosing light or
 * dark stamps `data-theme`, which the token sheet gives precedence over the
 * media query in both directions.
 *
 * The choice is a per-browser convenience, so localStorage is the right home
 * for it — wrapped, because a private window or blocked site data makes the
 * accessor itself throw.
 */

import { useEffect, useState } from "react";
import { Icon, type IconName } from "./Icon";

type Theme = "system" | "light" | "dark";

const STORAGE_KEY = "pm.theme";
const ORDER: Theme[] = ["system", "light", "dark"];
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
  return "system";
}

function apply(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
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
