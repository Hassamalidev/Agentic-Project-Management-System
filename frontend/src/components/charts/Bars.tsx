/**
 * Horizontal bars: the workhorse.
 *
 * Horizontal rather than vertical wherever the categories have names: a
 * person's name, an epic's title and "In Review" all read straight across at
 * the left of a row, where a column chart would either rotate them 45° or
 * truncate them.
 *
 * Two shapes, one component:
 *
 * - **Plain**: one value per row, all rows in the same hue. Categories like
 *   task type are *nominal*: there is no order to encode, and colouring each
 *   bar by its own value would spend the colour channel restating the length
 *   the bar already shows.
 * - **Stacked**: segments per row, part-to-whole across an ordered scale (to
 *   do → in progress → done), separated by a 2px gap in the surface colour.
 */

import { Fragment } from "react";
import {
  BAR_RADIUS,
  GAP,
  MAX_BAR,
  Tooltip,
  barPath,
  labelFits,
  useTooltip,
  useWidth,
} from "./chart-kit";

export interface BarSegment {
  key: string;
  label: string;
  value: number;
  color: string;
}

export interface BarRow {
  key: string;
  label: string;
  /** A short qualifier shown under the label: a key, a role, a total. */
  sublabel?: string;
  segments: BarSegment[];
  /** Replaces the computed total at the bar's tip. */
  valueLabel?: string;
  /** Rendered after the value in the tooltip title row. */
  unit?: string;
}

const ROW_HEIGHT = 30;
const LABEL_MAX = 170;
const VALUE_GUTTER = 46;
/** Average advance of the UI face at 10.5px, used for both sizing and clipping. */
const CHAR = 6.4;
/** Space between the label and the bar. Shared, or the column is sized to fit a
    label that `clip` then truncates anyway. */
const LABEL_PAD = 12;

export function Bars({ rows, unit = "tasks" }: { rows: BarRow[]; unit?: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { tip, hovered, show, hide } = useTooltip();

  const height = rows.length * ROW_HEIGHT;
  const labels = Math.min(
    LABEL_MAX,
    Math.max(64, ...rows.map((row) => row.label.length * CHAR + LABEL_PAD)),
  );
  const plotWidth = Math.max(40, width - labels - VALUE_GUTTER);
  const max = Math.max(1, ...rows.map((row) => total(row)));

  const barHeight = Math.min(MAX_BAR, ROW_HEIGHT - 8);

  return (
    <div className="chart-plot" ref={ref}>
      <svg
        width="100%"
        height={height}
        className={hovered ? "has-hover" : undefined}
        role="img"
        aria-label={`${rows.length} rows, longest ${max} ${unit}`}
      >
        {width > 0 &&
          rows.map((row, index) => {
            const y = index * ROW_HEIGHT;
            const barY = y + (ROW_HEIGHT - barHeight) / 2;
            const rowTotal = total(row);
            const drawable = row.segments.filter((segment) => segment.value > 0);

            let cursor = labels;
            return (
              <Fragment key={row.key}>
                <text
                  x={labels - 8}
                  y={y + ROW_HEIGHT / 2 + (row.sublabel ? -2 : 3.5)}
                  textAnchor="end"
                  className="axis-text"
                >
                  {clip(row.label, labels)}
                </text>
                {row.sublabel && (
                  <text x={labels - 8} y={y + ROW_HEIGHT / 2 + 9} textAnchor="end" className="axis-text">
                    <tspan style={{ opacity: 0.7 }}>{row.sublabel}</tspan>
                  </text>
                )}

                {/* The track shows how far short of the longest row this one
                    falls; without it a short bar reads as "small" rather than
                    "smaller than the others". */}
                <rect
                  x={labels}
                  y={barY}
                  width={plotWidth}
                  height={barHeight}
                  rx={BAR_RADIUS}
                  fill="var(--chart-track)"
                  opacity={0.5}
                />

                {drawable.map((segment, segmentIndex) => {
                  const raw = (segment.value / max) * plotWidth;
                  const isLast = segmentIndex === drawable.length - 1;
                  // Every segment but the last gives up 2px to the gap, so the
                  // separation is surface showing through rather than a stroke.
                  const segmentWidth = Math.max(1, raw - (isLast ? 0 : GAP));
                  const x = cursor;
                  cursor += raw;

                  const key = `${row.key}:${segment.key}`;
                  const reveal = () =>
                    show(key, {
                      x: x + segmentWidth / 2,
                      y: barY,
                      title: row.label,
                      rows: [
                        {
                          label: segment.label,
                          value: `${segment.value} ${row.unit ?? unit}`,
                          color: segment.color,
                        },
                      ],
                    });

                  const inlineLabel = drawable.length > 1 ? String(segment.value) : "";
                  return (
                    <Fragment key={segment.key}>
                      <path
                        d={barPath(x, barY, segmentWidth, barHeight, isLast ? "right" : "top")}
                        fill={segment.color}
                        className={hovered === key ? "mark is-hovered" : "mark"}
                        tabIndex={0}
                        role="graphics-symbol"
                        aria-label={`${row.label}, ${segment.label}: ${segment.value} ${row.unit ?? unit}`}
                        onPointerEnter={reveal}
                        onFocus={reveal}
                        onPointerLeave={hide}
                        onBlur={hide}
                      />
                      {/* Only label inside a segment when the text actually fits
                          with padding; a clipped number is worse than none,
                          and the tooltip and table both still carry it. */}
                      {inlineLabel && labelFits(inlineLabel, segmentWidth, 7) && (
                        <text
                          x={x + segmentWidth / 2}
                          y={barY + barHeight / 2 + 4}
                          textAnchor="middle"
                          className="value-label inverted"
                          pointerEvents="none"
                        >
                          {inlineLabel}
                        </text>
                      )}
                    </Fragment>
                  );
                })}

                <text
                  x={labels + (rowTotal / max) * plotWidth + 8}
                  y={y + ROW_HEIGHT / 2 + 4}
                  className="value-label"
                >
                  {row.valueLabel ?? rowTotal}
                </text>
              </Fragment>
            );
          })}
      </svg>
      <Tooltip tip={tip} width={width} />
    </div>
  );
}

function total(row: BarRow): number {
  return row.segments.reduce((sum, segment) => sum + segment.value, 0);
}

/** Trim a label to the width it has, with an ellipsis rather than a hard cut. */
function clip(text: string, width: number): string {
  const max = Math.floor((width - LABEL_PAD) / CHAR);
  return text.length <= max ? text : `${text.slice(0, Math.max(1, max - 1))}…`;
}
