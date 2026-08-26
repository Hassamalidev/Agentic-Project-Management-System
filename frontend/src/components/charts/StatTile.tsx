/**
 * A number that does not need a chart.
 *
 * "12 blocked" is a value, not a distribution: plotting it as a one-bar bar
 * chart would spend a whole card saying what four characters say better. The
 * tile is the chart.
 *
 * The delta is signed against a *named* period, "vs prior 7 days", never a
 * bare arrow, and its colour encodes direction × whether up is good, which is
 * why `goodDirection` is explicit rather than assumed: more tasks completed is
 * good, more overdue is not.
 */

import { Icon } from "@/components/Icon";
import type { ReactNode } from "react";

export function StatTile({
  label,
  value,
  unit,
  foot,
  delta,
  goodDirection = "up",
  alert = false,
}: {
  label: string;
  value: string | number;
  unit?: string;
  foot?: ReactNode;
  /** Change against the prior period, in the same units as `value`. */
  delta?: { value: number; period: string };
  goodDirection?: "up" | "down";
  /** Turns the tile red. Reserved for "someone must act", not for "high". */
  alert?: boolean;
}) {
  const direction = delta ? (delta.value > 0 ? "up" : delta.value < 0 ? "down" : "flat") : null;
  const good =
    direction === "flat" || direction === null
      ? "flat"
      : (direction === "up") === (goodDirection === "up")
        ? "up"
        : "down";

  return (
    <div className={alert ? "kpi is-alert" : "kpi"}>
      <span className="kpi-label">{label}</span>
      <span className="kpi-value">
        {value}
        {unit && <span className="kpi-unit">{unit}</span>}
      </span>
      <span className="kpi-foot">
        {delta && direction !== null && (
          <span className={`kpi-delta ${good}`}>
            {direction !== "flat" && (
              <Icon name={direction === "up" ? "arrow-up" : "arrow-down"} size={12} />
            )}
            {direction === "flat" ? "no change" : `${delta.value > 0 ? "+" : ""}${delta.value}`}
          </span>
        )}
        {delta && <span>{delta.period}</span>}
        {!delta && foot}
      </span>
    </div>
  );
}
