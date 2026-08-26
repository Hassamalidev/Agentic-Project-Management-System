/**
 * Vertical columns, for the two charts whose x-axis is genuinely a sequence:
 * sprint after sprint, and cycle-time bucket after cycle-time bucket.
 *
 * Supports one or two series. Two is the ceiling on purpose; a third would
 * need a third colour that means *identity*, and this palette has no
 * categorical hues by design. Where two series appear they are before/after of
 * the same measure (committed against delivered), so they take two steps of the
 * one ramp: the pale step is the plan, the dark step is what happened.
 */

import { Fragment } from "react";
import {
  GAP,
  MAX_BAR,
  Tooltip,
  allWhole,
  barPath,
  niceTicks,
  useTooltip,
  useWidth,
} from "./chart-kit";

export interface ColumnSeries {
  key: string;
  label: string;
  color: string;
  values: number[];
}

const HEIGHT = 176;
const AXIS_BAND = 26; // room for the x labels, inside the SVG's own height
const Y_GUTTER = 34;

export function Columns({
  labels,
  series,
  unit = "points",
  format = (value: number) => String(value),
}: {
  labels: string[];
  series: ColumnSeries[];
  unit?: string;
  format?: (value: number) => string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { tip, hovered, show, hide } = useTooltip();

  const plotHeight = HEIGHT - AXIS_BAND;
  const plotWidth = Math.max(40, width - Y_GUTTER);
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  const ticks = niceTicks(max, 4, allWhole(series.flatMap((s) => s.values)));
  const top = ticks[ticks.length - 1];
  const band = plotWidth / Math.max(labels.length, 1);

  // Cap the mark and let the band's leftover be air. Two series share the band,
  // separated by the same 2px surface gap used everywhere else.
  const groupWidth = Math.min(MAX_BAR * series.length + GAP, band * 0.62);
  const barWidth = (groupWidth - GAP * (series.length - 1)) / series.length;

  const y = (value: number) => plotHeight - (value / top) * plotHeight;

  // Label the peak only. A number over every column is the classic way to make
  // a chart unreadable; the y-axis carries the rest.
  const peak = series.length
    ? series[series.length - 1].values.reduce(
        (best, value, index) => (value > series[series.length - 1].values[best] ? index : best),
        0,
      )
    : -1;

  return (
    <div className="chart-plot" ref={ref}>
      <svg
        width="100%"
        height={HEIGHT}
        className={hovered ? "has-hover" : undefined}
        role="img"
        aria-label={`${labels.length} columns, peak ${format(max)} ${unit}`}
      >
        {width > 0 && (
          <>
            {ticks.map((tick) => (
              <Fragment key={tick}>
                <line
                  x1={Y_GUTTER}
                  x2={width}
                  y1={y(tick)}
                  y2={y(tick)}
                  className={tick === 0 ? "axis-line" : "grid-line"}
                />
                <text x={Y_GUTTER - 8} y={y(tick) + 3.5} textAnchor="end" className="axis-text">
                  {format(tick)}
                </text>
              </Fragment>
            ))}

            {labels.map((label, index) => {
              const centre = Y_GUTTER + band * index + band / 2;
              // One readout per column, listing every series at that x, so the
              // pointer never has to land on a particular bar to get a value.
              const reveal = () =>
                show(String(index), {
                  x: centre,
                  y: y(Math.max(...series.map((other) => other.values[index] ?? 0))),
                  title: label,
                  rows: series.map((other) => ({
                    label: other.label,
                    value: `${format(other.values[index] ?? 0)} ${unit}`,
                    color: other.color,
                  })),
                });

              return (
                <Fragment key={label + index}>
                  {series.map((s, seriesIndex) => {
                    const value = s.values[index] ?? 0;
                    const height = Math.max(value > 0 ? 2 : 0, (value / top) * plotHeight);
                    const x = centre - groupWidth / 2 + seriesIndex * (barWidth + GAP);
                    if (height <= 0) return null;
                    return (
                      <path
                        key={s.key}
                        d={barPath(x, plotHeight - height, barWidth, height, "top")}
                        fill={s.color}
                        className={hovered === String(index) ? "mark is-hovered" : "mark"}
                      />
                    );
                  })}

                  {/* One hit target for the whole band, drawn after the bars.
                      Per-series targets would stack on top of each other: the
                      upper one swallows every pointer event and the lower one
                      keeps the label a screen reader announces. */}
                  <rect
                    className="mark-hit"
                    x={centre - band / 2}
                    y={0}
                    width={band}
                    height={plotHeight}
                    tabIndex={0}
                    role="graphics-symbol"
                    aria-label={`${label}: ${series
                      .map((other) => `${other.label} ${format(other.values[index] ?? 0)}`)
                      .join(", ")} ${unit}`}
                    onPointerEnter={reveal}
                    onFocus={reveal}
                    onPointerLeave={hide}
                    onBlur={hide}
                  />

                  {index === peak && series.length > 0 && (
                    <text
                      x={centre}
                      y={y(series[series.length - 1].values[index]) - 6}
                      textAnchor="middle"
                      className="value-label"
                      pointerEvents="none"
                    >
                      {format(series[series.length - 1].values[index])}
                    </text>
                  )}

                  <text
                    x={centre}
                    y={plotHeight + 16}
                    textAnchor="middle"
                    className="axis-text"
                  >
                    {shorten(label, band)}
                  </text>
                </Fragment>
              );
            })}
          </>
        )}
      </svg>
      <Tooltip tip={tip} width={width} />
    </div>
  );
}

/** x labels get the band they sit in and no more. */
function shorten(text: string, band: number): string {
  const max = Math.max(3, Math.floor(band / 6.2));
  return text.length <= max ? text : `${text.slice(0, max - 1)}…`;
}
