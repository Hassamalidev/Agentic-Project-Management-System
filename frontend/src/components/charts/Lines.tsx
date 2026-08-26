/**
 * Lines over time: the burndown and the weekly flow.
 *
 * The crosshair is the point. A reader aims at a *date*, never at a 2px line,
 * so a hairline snaps to the nearest x position and the readout lists every
 * series at that x at once. Landing on a specific line is never required to
 * read its value.
 *
 * Both charts here plot two series on **one** y-axis. Two scales on one plot is
 * the single most misleading thing a chart can do; the alignment between them
 * is arbitrary, so the chart invents a correlation. Where two measures do not
 * share a scale, they get two cards.
 */

import { Fragment, useState } from "react";
import { Tooltip, allWhole, niceTicks, useTooltip, useWidth } from "./chart-kit";

export interface LineSeries {
  key: string;
  label: string;
  color: string;
  /** Null breaks the line: the burndown's actual stops at today. */
  values: (number | null)[];
  /** Fills under the line at 10%, a wash for a single series, never a block. */
  area?: boolean;
  /**
   * Reserved for reference lines (the burndown's ideal), where "this is not
   * measured, it is where measurement should land" is the whole meaning.
   * Never used for a data series.
   */
  reference?: boolean;
}

const HEIGHT = 190;
const AXIS_BAND = 24;
const Y_GUTTER = 34;
const DOT = 4;

export function Lines({
  labels,
  series,
  unit,
  format = (value: number) => String(Math.round(value * 10) / 10),
  tickEvery,
}: {
  labels: string[];
  series: LineSeries[];
  unit: string;
  format?: (value: number) => string;
  /** Draw every nth x label. Defaults to something that fits the width. */
  tickEvery?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { tip, show, hide } = useTooltip();
  const [active, setActive] = useState<number | null>(null);

  const plotHeight = HEIGHT - AXIS_BAND;
  const plotWidth = Math.max(40, width - Y_GUTTER);
  const max = Math.max(1, ...series.flatMap((s) => s.values.map((value) => value ?? 0)));
  const ticks = niceTicks(max, 4, allWhole(series.flatMap((s) => s.values)));
  const top = ticks[ticks.length - 1];

  const count = Math.max(labels.length, 1);
  const x = (index: number) =>
    Y_GUTTER + (count === 1 ? plotWidth / 2 : (index / (count - 1)) * plotWidth);
  const y = (value: number) => plotHeight - (value / top) * plotHeight;

  const every = tickEvery ?? Math.max(1, Math.ceil((count * 52) / Math.max(plotWidth, 1)));

  const reveal = (index: number) => {
    setActive(index);
    show(String(index), {
      x: x(index),
      y: 6,
      title: labels[index],
      rows: series
        .filter((s) => s.values[index] !== null && s.values[index] !== undefined)
        .map((s) => ({
          label: s.label,
          value: `${format(s.values[index] as number)} ${unit}`,
          color: s.color,
        })),
    });
  };

  const clear = () => {
    setActive(null);
    hide();
  };

  return (
    <div className="chart-plot" ref={ref}>
      <svg
        width="100%"
        height={HEIGHT}
        role="img"
        aria-label={`${series.map((s) => s.label).join(" and ")} over ${count} points`}
        onPointerLeave={clear}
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

            {active !== null && (
              <line x1={x(active)} x2={x(active)} y1={0} y2={plotHeight} className="crosshair" />
            )}

            {series.map((s) => {
              const points = s.values
                .map((value, index) => (value === null ? null : ([x(index), y(value)] as const)))
                .filter((point): point is readonly [number, number] => point !== null);
              if (points.length === 0) return null;

              return (
                <Fragment key={s.key}>
                  {s.area && points.length > 1 && (
                    <path
                      d={`${line(points)} L${points[points.length - 1][0]} ${plotHeight} L${points[0][0]} ${plotHeight} Z`}
                      fill={s.color}
                      opacity={0.1}
                    />
                  )}
                  <path
                    d={line(points)}
                    fill="none"
                    stroke={s.color}
                    strokeWidth={2}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeDasharray={s.reference ? "5 4" : undefined}
                  />
                  {/* End marker, ringed in the surface colour so it stays
                      legible where it crosses the other line. */}
                  {!s.reference && points.length > 0 && (
                    <circle
                      cx={points[points.length - 1][0]}
                      cy={points[points.length - 1][1]}
                      r={DOT}
                      fill={s.color}
                      stroke="var(--chart-surface)"
                      strokeWidth={2}
                    />
                  )}
                  {active !== null && s.values[active] !== null && s.values[active] !== undefined && (
                    <circle
                      cx={x(active)}
                      cy={y(s.values[active] as number)}
                      r={DOT}
                      fill={s.color}
                      stroke="var(--chart-surface)"
                      strokeWidth={2}
                    />
                  )}
                </Fragment>
              );
            })}

            {labels.map((label, index) => (
              <Fragment key={label + index}>
                {index % every === 0 && (
                  <text x={x(index)} y={plotHeight + 15} textAnchor="middle" className="axis-text">
                    {label}
                  </text>
                )}
                {/* A full-height band per x, so the pointer only has to be
                    nearest, never on the line. */}
                <rect
                  className="mark-hit"
                  x={x(index) - plotWidth / count / 2}
                  y={0}
                  width={Math.max(plotWidth / count, 8)}
                  height={plotHeight}
                  tabIndex={0}
                  role="graphics-symbol"
                  aria-label={`${label}: ${series
                    .map((s) => `${s.label} ${s.values[index] === null ? "no data" : format(s.values[index] as number)}`)
                    .join(", ")} ${unit}`}
                  onPointerEnter={() => reveal(index)}
                  onFocus={() => reveal(index)}
                  onBlur={clear}
                />
              </Fragment>
            ))}
          </>
        )}
      </svg>
      <Tooltip tip={tip} width={width} />
    </div>
  );
}

function line(points: readonly (readonly [number, number])[]): string {
  return points.map(([px, py], index) => `${index ? "L" : "M"}${px} ${py}`).join(" ");
}
