/**
 * Initials avatar with a tone derived from the person's name.
 *
 * Every avatar being the accent colour is one of the things that makes a team
 * list look generated: six identical orange circles carry no information. A
 * stable hash into a small warm ramp means the same person is the same colour
 * everywhere, and a row of assignees is distinguishable at a glance.
 *
 * The ramp stays inside the chai family — cinnamon, clove, amber and two
 * derived neighbours — so it reads as one palette rather than confetti.
 */

const TONES = [
  { bg: "#8d5a2b", fg: "#fff6e4" }, // cinnamon
  { bg: "#825e34", fg: "#fff6e4" }, // clove
  { bg: "#a4632a", fg: "#fff6e4" },
  { bg: "#6f5330", fg: "#fff6e4" },
  { bg: "#b07038", fg: "#241a10" },
  { bg: "#5e4a2c", fg: "#fff6e4" },
];

function toneFor(name: string): { bg: string; fg: string } {
  // djb2, truncated. Stable across reloads and machines, which matters because
  // the colour is effectively part of how people recognise each other here.
  let hash = 5381;
  for (let i = 0; i < name.length; i++) hash = ((hash << 5) + hash + name.charCodeAt(i)) >>> 0;
  return TONES[hash % TONES.length];
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function Avatar({
  name,
  size = "md",
  title,
}: {
  name: string;
  size?: "md" | "lg";
  title?: string;
}) {
  const tone = toneFor(name);
  return (
    <span
      className={size === "lg" ? "avatar avatar-lg" : "avatar"}
      style={{ "--avatar-bg": tone.bg, "--avatar-fg": tone.fg } as React.CSSProperties}
      title={title ?? name}
      aria-hidden={title ? undefined : true}
    >
      {initials(name)}
    </span>
  );
}

/** "5.00" -> "5", "0.50" -> "0.5". The API returns Numeric as a string. */
export function trimPoints(value: string): string {
  const n = Number(value);
  return Number.isNaN(n) ? value : String(n);
}
