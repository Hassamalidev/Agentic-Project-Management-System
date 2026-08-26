/**
 * The pieces every chart on the Insights tab is built from.
 *
 * Hand-rolled SVG rather than a charting library, for three reasons that all
 * point the same way. A library ships its own palette and its own idea of
 * spacing, and the whole point of this palette is that it was *computed* for
 * this interface, see `styles/charts.css`. Recharts plus d3-scale is roughly
 * 180 kB of JavaScript to draw eleven small panels. And the pieces below are
 * the whole of what those panels need: two scales, a frame, a tooltip and a
 * table.
 *
 * The conventions the charts share, all of them enforced here rather than
 * remembered per chart:
 *
 * - **Marks are thin.** Bars cap at 24px; the band's leftover is air, not fill.
 * - **A 2px gap in the surface colour separates touching marks**: stacked
 *   segments and adjacent bars alike. Never a stroke around a mark: an outline
 *   is ink that isn't data.
 * - **Hover dims the others.** Brightening the hovered fill would change the
 *   colour the reader is decoding.
 * - **Every chart has a table twin.** Tooltips enhance; they never gate a
 *   value. The pale end of the ramp is under 3:1 by design, and the table is
 *   what makes that legal.
 */

import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

// ---------------------------------------------------------------------------
// Palette access
// ---------------------------------------------------------------------------
/** The ordinal ramp, least → most. Both themes; the CSS swaps the hexes. */
export const RAMP_STEPS = 5;

/** `rampStep(0)` is the least end of a scale, `rampStep(4)` the most. */
export function rampStep(index: number): string {
  const clamped = Math.max(0, Math.min(RAMP_STEPS - 1, index));
  return `var(--chart-${clamped + 1})`;
}

/**
 * Spread `count` marks across the ramp so the ends are always used.
 *
 * Three categories should land on steps 1, 3, 5 rather than 1, 2, 3: using
 * only the pale third of a ramp wastes the contrast the ramp exists to provide.
 */
export function rampSpread(count: number): string[] {
  if (count <= 1) return [rampStep(2)];
  return Array.from({ length: count }, (_, i) =>
    rampStep(Math.round((i * (RAMP_STEPS - 1)) / (count - 1))),
  );
}

/** Width of the gap that separates two touching marks. */
export const GAP = 2;
/** Bars never grow past this, however wide their band is. */
export const MAX_BAR = 24;
/** Data-ends are rounded; the baseline end stays square. */
export const BAR_RADIUS = 4;

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------
/** Points are often halves; never render "3.00" or "3.5000". */
export function formatPoints(value: number): string {
  const rounded = Math.round(value * 100) / 100;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

export function formatDays(value: number | null): string {
  if (value === null) return "-";
  if (value < 1) return `${Math.round(value * 24)}h`;
  return `${Math.round(value * 10) / 10}d`;
}

export function formatShare(part: number, whole: number): string {
  if (!whole) return "0%";
  return `${Math.round((part / whole) * 100)}%`;
}

/** Dates arrive as plain "YYYY-MM-DD"; parse them as local, not as UTC. */
export function parseDay(value: string): Date {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, (m ?? 1) - 1, d ?? 1);
}

export function formatDayShort(value: string): string {
  return parseDay(value).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function formatDayLong(value: string): string {
  return parseDay(value).toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

/**
 * Axis ticks on clean numbers: 0 / 5 / 10, never 0 / 3.7 / 7.4.
 *
 * Returns at most `target + 1` values, always including 0 and a top that is at
 * or above `max`, so the axis can be read without decoding the data.
 *
 * `integer` forces a whole-number step. Counting axes need it: a chart whose
 * tallest bar is 2 otherwise gets a step of 0.5, and a formatter that rounds
 * for display then prints "0 1 1 2 2" up the side, an axis that appears to
 * repeat itself. Anything measured in points keeps fractional steps, because
 * half points are real.
 */
export function niceTicks(max: number, target = 4, integer = false): number[] {
  if (max <= 0) return [0, 1];
  const rawStep = max / target;
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const normalized = rawStep / magnitude;
  let step = (normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10) * magnitude;
  if (integer) step = Math.max(1, Math.round(step));

  const ticks: number[] = [];
  for (let value = 0; value <= max + step / 2; value += step) {
    ticks.push(Math.round(value * 1000) / 1000);
  }
  return ticks.length > 1 ? ticks : [0, step];
}

/** Whether every plotted value is a whole number, so the axis can be too. */
export function allWhole(values: (number | null | undefined)[]): boolean {
  return values.every((value) => value === null || value === undefined || Number.isInteger(value));
}

/**
 * Whether a label fits inside a mark of `size` px, with padding on both sides.
 *
 * Measured, not guessed: a clipped label is worse than no label, and
 * `overflow: hidden` on the segment would crop the first characters rather than
 * solve anything. 6.2px per character is the observed average advance of the UI
 * face at 11px semibold, close enough that the caller can fall back to the
 * tooltip well before text actually touches an edge.
 */
export function labelFits(text: string, size: number, padding = 12): boolean {
  return text.length * 6.2 + padding * 2 <= size;
}

// ---------------------------------------------------------------------------
// Measuring
// ---------------------------------------------------------------------------
/**
 * The rendered pixel width of an element.
 *
 * Charts are laid out in real pixels rather than a scaled `viewBox`, because a
 * viewBox scales the *text* too: the same chart would carry 9px labels in a
 * narrow card and 16px labels in a wide one, and label collision could not be
 * decided at render time.
 */
export function useWidth<T extends HTMLElement>(): [React.RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);

  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const update = () => setWidth(node.getBoundingClientRect().width);
    update();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", update);
      return () => window.removeEventListener("resize", update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return [ref as React.RefObject<T>, width];
}

// ---------------------------------------------------------------------------
// Tooltip
// ---------------------------------------------------------------------------
export interface TipRow {
  label: string;
  value: string;
  color?: string;
}

export interface TipState {
  x: number;
  y: number;
  title: string;
  rows: TipRow[];
}

/**
 * Hover state shared by a chart and its tooltip.
 *
 * `show` takes coordinates relative to the plot container, so a chart hands it
 * the centre of the mark rather than the pointer; the readout then stays put
 * while the pointer wanders inside a wide bar.
 */
export function useTooltip() {
  const [tip, setTip] = useState<TipState | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);

  const show = useCallback((key: string, state: TipState) => {
    setHovered(key);
    setTip(state);
  }, []);

  const hide = useCallback(() => {
    setHovered(null);
    setTip(null);
  }, []);

  // A tooltip anchored to a mark must not outlive a scroll that moved the mark.
  useEffect(() => {
    if (!tip) return;
    window.addEventListener("scroll", hide, { passive: true, capture: true });
    return () => window.removeEventListener("scroll", hide, { capture: true });
  }, [tip, hide]);

  return { tip, hovered, show, hide };
}

/** Renders the readout. `textContent` only; series names are untrusted data. */
export function Tooltip({ tip, width }: { tip: TipState | null; width: number }) {
  if (!tip) return null;
  // Keep the box inside the card: past the edges it would be clipped or would
  // widen the card and reflow the grid.
  const x = Math.max(58, Math.min(width - 58, tip.x));
  // A mark near the top of the plot has nothing above it but the card's own
  // heading, so the readout flips underneath rather than covering the title.
  const below = tip.y < 64;
  return (
    <div
      className={below ? "chart-tip below" : "chart-tip"}
      style={{ left: x, top: below ? tip.y + 16 : Math.max(tip.y - 8, 4) }}
      role="presentation"
    >
      <div className="tip-title">{tip.title}</div>
      {tip.rows.map((row) => (
        <div className="tip-row" key={row.label}>
          {row.color && <span className="tip-key" style={{ background: row.color }} />}
          <span>{row.label}</span>
          <span className="tip-value">{row.value}</span>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Frame
// ---------------------------------------------------------------------------
export interface TableView {
  columns: string[];
  rows: (string | number)[][];
}

/**
 * A chart card: heading, note, plot, legend, and the table twin behind a toggle.
 *
 * The table is not optional decoration. Several marks here sit below 3:1
 * against the card, which the colour checks permit only when the values are
 * reachable another way; this is that way, and it is also the answer for
 * screen readers, for printing, and for anyone who would simply rather read the
 * numbers.
 */
export function ChartCard({
  title,
  note,
  wide = false,
  table,
  legend,
  footer,
  empty,
  children,
}: {
  title: string;
  note?: ReactNode;
  wide?: boolean;
  table?: TableView;
  legend?: ReactNode;
  footer?: ReactNode;
  /** Shown instead of the plot when there is nothing to draw. */
  empty?: string;
  children: ReactNode;
}) {
  const [showTable, setShowTable] = useState(false);
  const tableId = useId();

  return (
    <section className={wide ? "chart-card span-2" : "chart-card"}>
      <div className="chart-head">
        <h3>{title}</h3>
        {table && (
          <button
            type="button"
            className="chart-toggle"
            aria-pressed={showTable}
            aria-controls={tableId}
            onClick={() => setShowTable((v) => !v)}
          >
            {showTable ? "Chart" : "Table"}
          </button>
        )}
      </div>
      {note && <p className="chart-note">{note}</p>}

      {empty ? (
        <div className="chart-empty">{empty}</div>
      ) : showTable && table ? (
        <div className="chart-table" id={tableId}>
          <table>
            <thead>
              <tr>
                {table.columns.map((column) => (
                  <th key={column} scope="col">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((row, index) => (
                <tr key={index}>
                  {row.map((cell, cellIndex) =>
                    cellIndex === 0 ? (
                      <th key={cellIndex} scope="row">
                        {cell}
                      </th>
                    ) : (
                      <td key={cellIndex}>{cell}</td>
                    ),
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          {children}
          {legend}
        </>
      )}
      {footer}
    </section>
  );
}

/**
 * The identity channel that never depends on colour perception.
 *
 * Present whenever there are two or more series; a single-series chart gets
 * none, because the title already names what is plotted and a one-swatch box
 * only restates it.
 */
export function Legend({
  items,
  variant = "rect",
}: {
  items: { label: string; color: string; value?: string }[];
  variant?: "rect" | "line";
}) {
  if (items.length < 2) return null;
  return (
    <ul className="chart-legend">
      {items.map((item) => (
        <li key={item.label}>
          <span
            className={variant === "line" ? "legend-key line" : "legend-key"}
            style={{ background: item.color }}
          />
          <span>{item.label}</span>
          {item.value !== undefined && <span className="legend-value">{item.value}</span>}
        </li>
      ))}
    </ul>
  );
}

/**
 * A rounded-at-the-data-end rectangle.
 *
 * A bar grows from a baseline, so only the growing end is rounded; rounding
 * both ends detaches the bar from its axis and makes short bars read as pills
 * floating in space.
 */
export function barPath(
  x: number,
  y: number,
  width: number,
  height: number,
  side: "top" | "right",
): string {
  const r = Math.min(BAR_RADIUS, side === "top" ? height : width, side === "top" ? width / 2 : height / 2);
  if (r <= 0.5) return `M${x} ${y}h${width}v${height}h${-width}z`;

  if (side === "top") {
    return `M${x} ${y + height}V${y + r}a${r} ${r} 0 0 1 ${r} ${-r}h${width - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}V${y + height}z`;
  }
  return `M${x} ${y}h${width - r}a${r} ${r} 0 0 1 ${r} ${r}v${height - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}H${x}z`;
}
