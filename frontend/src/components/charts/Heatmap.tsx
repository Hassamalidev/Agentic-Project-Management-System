/**
 * Completions per day, a quarter at a time.
 *
 * A heatmap is a grid of magnitudes, so it takes the sequential ramp: one hue,
 * more-is-darker (more-is-lighter in dark mode). The empty days are drawn, not
 * skipped; the quiet stretches are what give the busy ones their shape, and a
 * grid with holes in it would read as missing data rather than as no work.
 *
 * Four levels, not nine. Past a handful of steps adjacent bins stop being
 * distinguishable and the grid turns into decoration; the tooltip and the table
 * carry the exact counts.
 */

import { Fragment } from "react";
import type { ActivityDay } from "@/lib/insight-types";
import { Tooltip, formatDayLong, parseDay, rampStep, useTooltip, useWidth } from "./chart-kit";

const CELL = 14;
const GRID_GAP = 3;
const TOP_BAND = 14;
const LEFT_BAND = 24;

/** Level 0 is "nothing happened" and is deliberately not a ramp step. */
const LEVELS = ["var(--chart-track)", rampStep(1), rampStep(2), rampStep(3), rampStep(4)];

export function Heatmap({ days, unit = "done" }: { days: ActivityDay[]; unit?: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { tip, hovered, show, hide } = useTooltip();

  // Columns are weeks starting Monday, so the first column is padded out to
  // whatever weekday the window happens to begin on.
  const lead = days.length ? (parseDay(days[0].day).getDay() + 6) % 7 : 0;
  const cells: (ActivityDay | null)[] = [...Array(lead).fill(null), ...days];
  const weeks = Math.ceil(cells.length / 7);
  const busiest = Math.max(1, ...days.map((day) => day.completed));

  const height = TOP_BAND + 7 * (CELL + GRID_GAP);
  const gridWidth = LEFT_BAND + weeks * (CELL + GRID_GAP);

  return (
    <div className="chart-plot" ref={ref}>
      <svg
        width="100%"
        height={height}
        viewBox={`0 0 ${Math.max(gridWidth, width || gridWidth)} ${height}`}
        preserveAspectRatio="xMinYMin meet"
        className={hovered ? "has-hover" : undefined}
        role="img"
        aria-label={`Daily completions over ${days.length} days, busiest ${busiest}`}
      >
        {["Mon", "Wed", "Fri"].map((label, index) => (
          <text
            key={label}
            x={0}
            y={TOP_BAND + index * 2 * (CELL + GRID_GAP) + CELL - 2}
            className="axis-text"
          >
            {label}
          </text>
        ))}

        {cells.map((day, index) => {
          if (!day) return null;
          const week = Math.floor(index / 7);
          const weekday = index % 7;
          const x = LEFT_BAND + week * (CELL + GRID_GAP);
          const y = TOP_BAND + weekday * (CELL + GRID_GAP);
          const level = day.completed === 0 ? 0 : levelFor(day.completed, busiest);

          const reveal = () =>
            show(day.day, {
              x: x + CELL / 2,
              y,
              title: formatDayLong(day.day),
              rows: [
                {
                  label: unit,
                  value: String(day.completed),
                  color: LEVELS[level],
                },
              ],
            });

          const first = parseDay(day.day).getDate();
          return (
            <Fragment key={day.day}>
              {/* A month label above the column where the month turns over. */}
              {first <= 7 && weekday === 0 && (
                <text x={x} y={TOP_BAND - 4} className="axis-text">
                  {parseDay(day.day).toLocaleDateString(undefined, { month: "short" })}
                </text>
              )}
              <rect
                x={x}
                y={y}
                width={CELL}
                height={CELL}
                rx={2}
                fill={LEVELS[level]}
                className={hovered === day.day ? "mark is-hovered" : "mark"}
                tabIndex={0}
                role="graphics-symbol"
                aria-label={`${formatDayLong(day.day)}: ${day.completed} ${unit}`}
                onPointerEnter={reveal}
                onFocus={reveal}
                onPointerLeave={hide}
                onBlur={hide}
              />
            </Fragment>
          );
        })}
      </svg>
      <Tooltip tip={tip} width={width} />

      <div className="heat-scale">
        <span>Quiet</span>
        {LEVELS.map((color, index) => (
          <span key={index} className="swatch" style={{ background: color }} />
        ))}
        <span>{busiest} in a day</span>
      </div>
    </div>
  );
}

/** Quartiles of the busiest day, so the scale adapts to the team's cadence. */
function levelFor(value: number, busiest: number): number {
  const share = value / busiest;
  if (share <= 0.25) return 1;
  if (share <= 0.5) return 2;
  if (share <= 0.75) return 3;
  return 4;
}
