/**
 * Part-to-whole, at a glance.
 *
 * A donut is the right form only for a handful of segments whose *rough* shares
 * are the story: "most of this project has not started yet". It is the wrong
 * form for comparing values that are close, because the eye compares angles
 * badly; that is what the legend's numbers beside it are for, and why every
 * segment carries its count and share there rather than only in a tooltip.
 *
 * Segments are separated by a real gap in the surface colour, not by a stroke.
 */

import { GAP, Tooltip, formatShare, useTooltip, useWidth } from "./chart-kit";

export interface DonutSlice {
  key: string;
  label: string;
  value: number;
  color: string;
}

const SIZE = 168;
const THICKNESS = 26;

export function Donut({
  slices,
  centreLabel,
  unit = "tasks",
}: {
  slices: DonutSlice[];
  /** Sits under the total in the middle. Keep it to a word or two. */
  centreLabel: string;
  unit?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { tip, hovered, show, hide } = useTooltip();

  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  const drawn = slices.filter((slice) => slice.value > 0);

  const cx = SIZE / 2;
  const cy = SIZE / 2;
  const outer = SIZE / 2 - 1;
  const inner = outer - THICKNESS;
  const mid = (outer + inner) / 2;
  // The gap is specified in pixels and applied as an angle, so it stays 2px
  // wide however many segments there are.
  const pad = drawn.length > 1 ? GAP / mid : 0;

  let angle = -Math.PI / 2; // 12 o'clock
  const arcs = drawn.map((slice) => {
    const sweep = (slice.value / total) * Math.PI * 2;
    const start = angle + pad / 2;
    const end = angle + sweep - pad / 2;
    angle += sweep;
    return { slice, start: end > start ? start : angle - sweep, end: Math.max(end, start) };
  });

  /** Keyboard focus must show exactly what hover shows. */
  const reveal = (slice: DonutSlice, start: number, end: number) => () => {
    const centre = (start + end) / 2;
    show(slice.key, {
      x: cx + Math.cos(centre) * mid,
      y: cy + Math.sin(centre) * mid,
      title: slice.label,
      rows: [
        { label: unit, value: String(slice.value), color: slice.color },
        { label: "share", value: formatShare(slice.value, total) },
      ],
    });
  };

  return (
    <div className="donut-wrap">
      <div className="chart-plot" ref={ref} style={{ flex: "0 0 auto" }}>
        <svg
          width={SIZE}
          height={SIZE}
          viewBox={`0 0 ${SIZE} ${SIZE}`}
          className={hovered ? "has-hover" : undefined}
          role="img"
          aria-label={`${centreLabel}: ${total} ${unit} across ${drawn.length} groups`}
        >
          {total === 0 && (
            <circle cx={cx} cy={cy} r={mid} fill="none" stroke="var(--chart-track)" strokeWidth={THICKNESS} />
          )}

          {/* One slice at 100% cannot be an arc; an arc from a point to itself
              is empty, so it is drawn as a ring instead. */}
          {arcs.length === 1 && (
            <circle
              cx={cx}
              cy={cy}
              r={mid}
              fill="none"
              stroke={arcs[0].slice.color}
              strokeWidth={THICKNESS}
              className="mark is-hovered"
            />
          )}

          {arcs.length > 1 &&
            arcs.map(({ slice, start, end }) => {
              const isHovered = hovered === slice.key;
              return (
                <path
                  key={slice.key}
                  d={ringSegment(cx, cy, outer, inner, start, end)}
                  fill={slice.color}
                  className={isHovered ? "mark is-hovered" : "mark"}
                  tabIndex={0}
                  role="graphics-symbol"
                  aria-label={`${slice.label}: ${slice.value} ${unit}, ${formatShare(slice.value, total)}`}
                  onPointerEnter={reveal(slice, start, end)}
                  onFocus={reveal(slice, start, end)}
                  onPointerLeave={hide}
                  onBlur={hide}
                />
              );
            })}

          <g className="donut-centre">
            <text x={cx} y={cy + 2} className="centre-value">
              {total}
            </text>
            <text x={cx} y={cy + 18} className="centre-label">
              {centreLabel}
            </text>
          </g>
        </svg>
        <Tooltip tip={tip} width={width || SIZE} />
      </div>

      {/* The legend doubles as the direct labelling: name, count and share, so
          identity never rests on telling two ramp steps apart. */}
      <ul className="donut-legend">
        {slices.map((slice) => (
          <li key={slice.key}>
            <span className="legend-key" style={{ background: slice.value ? slice.color : "var(--chart-track)" }} />
            <span className="legend-name">{slice.label}</span>
            <span className="legend-value">{slice.value}</span>
            <span className="legend-share">{formatShare(slice.value, total)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** An annular sector: outer arc out, inner arc back. */
function ringSegment(
  cx: number,
  cy: number,
  outer: number,
  inner: number,
  start: number,
  end: number,
): string {
  const large = end - start > Math.PI ? 1 : 0;
  const x0 = cx + Math.cos(start) * outer;
  const y0 = cy + Math.sin(start) * outer;
  const x1 = cx + Math.cos(end) * outer;
  const y1 = cy + Math.sin(end) * outer;
  const x2 = cx + Math.cos(end) * inner;
  const y2 = cy + Math.sin(end) * inner;
  const x3 = cx + Math.cos(start) * inner;
  const y3 = cy + Math.sin(start) * inner;

  return [
    `M${x0} ${y0}`,
    `A${outer} ${outer} 0 ${large} 1 ${x1} ${y1}`,
    `L${x2} ${y2}`,
    `A${inner} ${inner} 0 ${large} 0 ${x3} ${y3}`,
    "Z",
  ].join(" ");
}