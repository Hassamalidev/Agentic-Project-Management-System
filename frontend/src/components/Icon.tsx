/**
 * A small, hand-picked icon set drawn on a 24px grid at 1.6 stroke.
 *
 * These replace the unicode glyphs (◇ ● ▣) the first pass used. Glyphs render
 * at whatever weight and baseline the system font decides, so they never quite
 * line up with the text beside them, which is most of why an interface built
 * from them looks approximate. Real paths sit on the baseline, take
 * `currentColor`, and scale cleanly.
 *
 * Kept deliberately small: every icon here earns its place by appearing in the
 * product. Adding one is cheap; carrying an unused set is not.
 */

import type { SVGProps } from "react";

export type IconName =
  | "board"
  | "projects"
  | "people"
  | "shield"
  | "history"
  | "inbox"
  | "search"
  | "plus"
  | "check"
  | "x"
  | "alert"
  | "info"
  | "sun"
  | "moon"
  | "monitor"
  | "chevron-right"
  | "chevron-down"
  | "calendar"
  | "subtasks"
  | "blocked"
  | "arrow-up"
  | "arrow-down"
  | "task"
  | "bug"
  | "story"
  | "chore"
  | "spike"
  | "sprint"
  | "epic"
  | "filter"
  | "logout"
  | "key"
  | "copy"
  | "settings"
  | "keyboard"
  | "external"
  | "chart";

const PATHS: Record<IconName, React.ReactNode> = {
  board: (
    <>
      <rect x="3" y="4" width="5.5" height="16" rx="1.5" />
      <rect x="9.75" y="4" width="5.5" height="11" rx="1.5" />
      <rect x="16.5" y="4" width="4.5" height="7" rx="1.5" />
    </>
  ),
  projects: (
    <>
      <path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h4l2 2.5h7A1.5 1.5 0 0 1 19 10v7a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 3 17z" />
    </>
  ),
  people: (
    <>
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3.5 19.5a5.5 5.5 0 0 1 11 0" />
      <path d="M16 5.4a3.2 3.2 0 0 1 0 5.2M17.5 14.6a5.5 5.5 0 0 1 3 4.9" />
    </>
  ),
  shield: <path d="M12 3.2 19 6v5.4c0 4-2.9 7.5-7 9.4-4.1-1.9-7-5.4-7-9.4V6z" />,
  history: (
    <>
      <path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1" />
      <path d="M3.2 4.4v4.2h4.2" />
      <path d="M12 7.6V12l3 1.8" />
    </>
  ),
  inbox: (
    <>
      <path d="M3.5 13.5 6 5.5h12l2.5 8" />
      <path d="M3.5 13.5h4l1 2.5h7l1-2.5h4v4a1.5 1.5 0 0 1-1.5 1.5H5a1.5 1.5 0 0 1-1.5-1.5z" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="6.2" />
      <path d="m15.6 15.6 4.2 4.2" />
    </>
  ),
  plus: <path d="M12 5.5v13M5.5 12h13" />,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  x: <path d="m6.5 6.5 11 11M17.5 6.5l-11 11" />,
  alert: (
    <>
      <path d="M12 4.2 21 19.5H3z" />
      <path d="M12 10v4M12 17h.01" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="8.4" />
      <path d="M12 11v5M12 8h.01" />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.8v2.2M12 19v2.2M4.6 4.6l1.6 1.6M17.8 17.8l1.6 1.6M2.8 12H5M19 12h2.2M4.6 19.4l1.6-1.6M17.8 6.2l1.6-1.6" />
    </>
  ),
  moon: <path d="M20 13.4A8.4 8.4 0 0 1 10.6 4a8.4 8.4 0 1 0 9.4 9.4" />,
  monitor: (
    <>
      <rect x="3" y="4.5" width="18" height="12" rx="1.8" />
      <path d="M9 20h6M12 16.5V20" />
    </>
  ),
  "chevron-right": <path d="m9.5 5.5 6.5 6.5-6.5 6.5" />,
  "chevron-down": <path d="m5.5 9.5 6.5 6.5 6.5-6.5" />,
  calendar: (
    <>
      <rect x="3.5" y="5.5" width="17" height="15" rx="1.8" />
      <path d="M3.5 10h17M8 3.5v4M16 3.5v4" />
    </>
  ),
  subtasks: (
    <>
      <path d="M5 5.5h6M5 5.5v9a2 2 0 0 0 2 2h4" />
      <rect x="13" y="3" width="6" height="5" rx="1.3" />
      <rect x="13" y="14" width="6" height="5" rx="1.3" />
    </>
  ),
  blocked: (
    <>
      <circle cx="12" cy="12" r="8.4" />
      <path d="m6.5 6.5 11 11" />
    </>
  ),
  "arrow-up": <path d="M12 19V5.5M6.5 11 12 5.5 17.5 11" />,
  "arrow-down": <path d="M12 5v13.5M6.5 13l5.5 5.5L17.5 13" />,
  // Task-type marks: distinct silhouettes so they read at 13px on a card.
  task: <rect x="5" y="5" width="14" height="14" rx="3" />,
  bug: (
    <>
      <rect x="7.5" y="8" width="9" height="11" rx="4.5" />
      <path d="M9.5 6.2 11 8m3.5-1.8L13 8M4.5 11h3M16.5 11h3M4.5 16h3M16.5 16h3" />
    </>
  ),
  story: <path d="M12 4.6 14.5 9.6l5.5.8-4 3.9.95 5.5L12 17.2l-4.95 2.6.95-5.5-4-3.9 5.5-.8z" />,
  chore: (
    <>
      <circle cx="12" cy="12" r="3.2" />
      <path d="M12 3.5v2.4M12 18.1v2.4M4.9 7.8l2.1 1.2M17 15l2.1 1.2M4.9 16.2 7 15M17 9l2.1-1.2" />
    </>
  ),
  spike: <path d="M12 3.5 20 20H4z" />,
  sprint: (
    <>
      <circle cx="12" cy="12" r="8.4" />
      <path d="M12 6.6V12l3.6 2.1" />
    </>
  ),
  epic: (
    <>
      <path d="M4 6.5A1.5 1.5 0 0 1 5.5 5h13A1.5 1.5 0 0 1 20 6.5V19l-4-2.6-4 2.6-4-2.6L4 19z" />
    </>
  ),
  filter: <path d="M3.5 5.5h17l-6.5 7.6V19l-4 1.8v-7.7z" />,
  logout: (
    <>
      <path d="M14.5 8V5.5A1.5 1.5 0 0 0 13 4H5.5A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20H13a1.5 1.5 0 0 0 1.5-1.5V16" />
      <path d="M9.5 12h11M17.5 8.5 21 12l-3.5 3.5" />
    </>
  ),
  key: (
    <>
      <circle cx="8" cy="12" r="4.2" />
      <path d="M12.2 12H20.5M18 12v3M15.4 12v2.2" />
    </>
  ),
  copy: (
    <>
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3.1" />
      <path d="M19.4 14.5a1.6 1.6 0 0 0 .32 1.77l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.6 1.6 0 0 0-1.77-.32 1.6 1.6 0 0 0-.97 1.47V21a2 2 0 1 1-4 0v-.11a1.6 1.6 0 0 0-1.05-1.47 1.6 1.6 0 0 0-1.77.32l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.6 1.6 0 0 0 .32-1.77 1.6 1.6 0 0 0-1.47-.97H3a2 2 0 1 1 0-4h.11a1.6 1.6 0 0 0 1.47-1.05 1.6 1.6 0 0 0-.32-1.77l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.6 1.6 0 0 0 1.77.32H9a1.6 1.6 0 0 0 .97-1.47V3a2 2 0 1 1 4 0v.11a1.6 1.6 0 0 0 .97 1.47 1.6 1.6 0 0 0 1.77-.32l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.6 1.6 0 0 0-.32 1.77V9a1.6 1.6 0 0 0 1.47.97H21a2 2 0 1 1 0 4h-.11a1.6 1.6 0 0 0-1.47.97z" />
    </>
  ),
  keyboard: (
    <>
      <rect x="2.5" y="6" width="19" height="12" rx="2" />
      <path d="M6 9.5h.01M9.5 9.5h.01M13 9.5h.01M16.5 9.5h.01M6 13h.01M18 13h.01M9.5 14.5h5" />
    </>
  ),
  chart: (
    <>
      <path d="M4 20.5h16" />
      <path d="M7 20.5v-6M12 20.5V7M17 20.5v-9" />
    </>
  ),
  external: (
    <>
      <path d="M14 4.5h5.5V10" />
      <path d="M19.5 4.5 11 13" />
      <path d="M18 14v5a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 19V7.5A1.5 1.5 0 0 1 5 6h5" />
    </>
  ),
};

interface IconProps extends Omit<SVGProps<SVGSVGElement>, "name"> {
  name: IconName;
  size?: number;
  /** Filled marks read better than outlines at card size for task types. */
  filled?: boolean;
}

export function Icon({ name, size = 16, filled = false, className, ...rest }: IconProps) {
  return (
    <svg
      className={className ? `icon ${className}` : "icon"}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill={filled ? "currentColor" : "none"}
      stroke={filled ? "none" : "currentColor"}
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {PATHS[name]}
    </svg>
  );
}

/** Task type to icon. Kept next to the set so a new type fails loudly here. */
export const TASK_TYPE_ICON: Record<string, IconName> = {
  task: "task",
  bug: "bug",
  story: "story",
  chore: "chore",
  spike: "spike",
};
