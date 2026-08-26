/**
 * The Insights tab: eleven panels over one snapshot of the project.
 *
 * One request feeds all of them. A dashboard that fetched per panel would show
 * numbers that disagree with each other while they arrived, and would spend its
 * whole latency budget on round trips.
 *
 * Filters sit in a single row above everything they scope, never inside a card,
 * so every panel below always describes the same slice of work. The two time
 * series and the burndown are the deliberate exception, and say so on their
 * cards: a "last 12 weeks" chart narrowed to the current sprint would be a
 * chart of one bar.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "@/lib/api";
import { EmptyState, Notice, Spinner } from "@/components/ui";
import { Bars, type BarRow } from "@/components/charts/Bars";
import { ChartCard, formatDayShort, formatDays, formatPoints, rampSpread, rampStep } from "@/components/charts/chart-kit";
import { Columns } from "@/components/charts/Columns";
import { Donut } from "@/components/charts/Donut";
import { Heatmap } from "@/components/charts/Heatmap";
import { Legend } from "@/components/charts/chart-kit";
import { Lines } from "@/components/charts/Lines";
import { StatTile } from "@/components/charts/StatTile";
import type { EpicProgress, ProjectDetail, SprintStats } from "@/lib/pm-types";
import type { ProjectInsights } from "@/lib/insight-types";

/** One scale, learned once: pale = not started, dark = finished. */
const CATEGORY_COLORS = rampSpread(3);
const CONTEXT = "var(--chart-muted)";

export function InsightsTab({
  project,
  sprints,
  epics,
}: {
  project: ProjectDetail;
  sprints: SprintStats[];
  epics: EpicProgress[];
}) {
  const [sprintFilter, setSprintFilter] = useState("");
  const [epicFilter, setEpicFilter] = useState("");

  const insights = useQuery({
    queryKey: ["insights", project.id, sprintFilter, epicFilter],
    queryFn: () =>
      api.get<ProjectInsights>(`/projects/${project.id}/insights`, {
        sprint_id: sprintFilter || undefined,
        epic_id: epicFilter || undefined,
      }),
    // Holding the previous panels while a filter refetches is what stops the
    // grid collapsing and jumping back on every select.
    placeholderData: (previous) => previous,
  });

  if (insights.isLoading) return <Spinner />;
  if (insights.isError) {
    return (
      <Notice kind="error" title="Could not load insights">
        {insights.error instanceof ApiError
          ? insights.error.message
          : "The project's roll-ups could not be computed."}
      </Notice>
    );
  }
  if (!insights.data) return null;

  const data = insights.data;
  const s = data.summary;
  const filtered = Boolean(sprintFilter || epicFilter);

  return (
    <div className="stack">
      <div className="insights-toolbar">
        {sprints.length > 0 && (
          <select
            value={sprintFilter}
            onChange={(e) => setSprintFilter(e.target.value)}
            aria-label="Scope insights to a sprint"
          >
            <option value="">All work</option>
            {sprints.map((sprint) => (
              <option key={sprint.id} value={sprint.id}>
                {sprint.name}
                {sprint.status === "active" ? " (active)" : ""}
              </option>
            ))}
          </select>
        )}
        {epics.length > 0 && (
          <select
            value={epicFilter}
            onChange={(e) => setEpicFilter(e.target.value)}
            aria-label="Scope insights to an epic"
          >
            <option value="">All epics</option>
            {epics.map((epic) => (
              <option key={epic.id} value={epic.id}>
                {epic.name}
              </option>
            ))}
          </select>
        )}
        {filtered && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setSprintFilter("");
              setEpicFilter("");
            }}
          >
            clear filters
          </button>
        )}
        <span className="muted">
          {s.total_tasks} {s.total_tasks === 1 ? "task" : "tasks"} · subtasks roll up to their
          parent
        </span>
      </div>

      {s.total_tasks === 0 ? (
        <EmptyState title="Nothing to measure yet." icon="chart">
          {filtered
            ? "No tasks match this filter."
            : "Insights appear once the project has tasks on its board."}
        </EmptyState>
      ) : (
        <div className={insights.isFetching ? "insights-body is-stale" : "insights-body"}>
          <div className="kpi-row">
            <StatTile
              label="Completed"
              value={s.done_tasks}
              unit={`of ${s.total_tasks}`}
              foot={`${Math.round((s.done_tasks / s.total_tasks) * 100)}% of the board`}
            />
            <StatTile
              label="Shipped this week"
              value={s.completed_last_7}
              delta={{ value: s.completed_last_7 - s.completed_prior_7, period: "vs prior 7 days" }}
            />
            <StatTile
              label="In progress"
              value={s.in_progress_tasks}
              foot={`${s.blocked_tasks} blocked`}
            />
            <StatTile
              label="Overdue"
              value={s.overdue_tasks}
              alert={s.overdue_tasks > 0}
              goodDirection="down"
              foot={`${s.due_soon_tasks} due within 7 days`}
            />
            <StatTile
              label="Median cycle time"
              value={formatDays(s.median_cycle_days)}
              foot={
                s.median_lead_days === null
                  ? "no finished work yet"
                  : `${formatDays(s.median_lead_days)} from raised to done`
              }
            />
            <StatTile
              label="Points delivered"
              value={formatPoints(s.done_points)}
              unit={`of ${formatPoints(s.total_points)}`}
              foot={`${s.unestimated_tasks} unestimated`}
            />
          </div>

          {/* Ordered in threes around the two full-width panels, so the grid
              never leaves a hole: a wide card that lands mid-row pushes its
              neighbours down and the column beside it stays empty. */}
          <div className="chart-grid">
            <PipelineCard data={data} />
            <StatusCard data={data} />
            <PriorityCard data={data} />
            {data.burndown && <BurndownCard data={data} />}
            <VelocityCard data={data} />
            <FlowCard data={data} />
            <TypeCard data={data} />
            <TeamCard data={data} />
            <CycleCard data={data} />
            <EpicCard data={data} />
            <ActivityCard data={data} />
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Panels
// ---------------------------------------------------------------------------

/** Where the work sits, column by column, in board order. */
function PipelineCard({ data }: { data: ProjectInsights }) {
  const colors = rampSpread(data.by_state.length);
  const rows: BarRow[] = data.by_state.map((state, index) => ({
    key: state.state_id,
    label: state.name,
    sublabel: state.points ? `${formatPoints(state.points)} pts` : undefined,
    segments: [
      { key: "count", label: "tasks", value: state.task_count, color: colors[index] },
    ],
  }));

  return (
    <ChartCard
      title="Delivery pipeline"
      note="Cards per board column, left to right as the board reads. A column that has swollen is where work is queueing."
      table={{
        columns: ["Column", "Tasks", "Points"],
        rows: data.by_state.map((state) => [state.name, state.task_count, formatPoints(state.points)]),
      }}
    >
      <Bars rows={rows} unit="tasks" />
    </ChartCard>
  );
}

/** The pie chart: to do / in progress / done. */
function StatusCard({ data }: { data: ProjectInsights }) {
  const total = data.by_category.reduce((sum, slice) => sum + slice.task_count, 0);
  return (
    <ChartCard
      title="Where the work stands"
      note="Every card on the board, grouped into the three states a column can be in."
      table={{
        columns: ["State", "Tasks", "Points", "Share"],
        rows: data.by_category.map((slice) => [
          slice.label,
          slice.task_count,
          formatPoints(slice.points),
          total ? `${Math.round((slice.task_count / total) * 100)}%` : "0%",
        ]),
      }}
    >
      <Donut
        centreLabel="tasks"
        slices={data.by_category.map((slice, index) => ({
          key: slice.category,
          label: slice.label,
          value: slice.task_count,
          color: CATEGORY_COLORS[index],
        }))}
      />
    </ChartCard>
  );
}

/** The second pie: priority mix, darkest at the urgent end. */
function PriorityCard({ data }: { data: ProjectInsights }) {
  // Priority is an ordered scale, so it is drawn as one; urgent takes the
  // darkest step, lowest the palest, and the ramp itself says which is which.
  const colors = rampSpread(data.by_priority.length).slice().reverse();
  const open = data.by_priority.map((slice) => ({
    ...slice,
    open: slice.task_count - slice.done_count,
  }));

  return (
    <ChartCard
      title="Priority mix"
      note="Open cards only. Finished work has no priority left to act on."
      table={{
        columns: ["Priority", "Open", "Done", "Overdue"],
        rows: open.map((slice) => [slice.label, slice.open, slice.done_count, slice.overdue_count]),
      }}
    >
      <Donut
        centreLabel="open"
        slices={open.map((slice, index) => ({
          key: slice.priority,
          label: slice.label,
          value: slice.open,
          color: colors[index],
        }))}
      />
    </ChartCard>
  );
}

/** Points left against the straight line from the commitment to zero. */
function BurndownCard({ data }: { data: ProjectInsights }) {
  const burndown = data.burndown!;
  const overspill = burndown.scope_points - burndown.committed_points;

  return (
    <ChartCard
      title={`Burndown · ${burndown.sprint_name}`}
      wide
      note={
        <>
          Points still open each day against the ideal path from{" "}
          {formatPoints(burndown.committed_points)} committed to zero. Always the whole sprint,
          whatever the filter above says.
          {overspill > 0 && (
            <> Scope has grown {formatPoints(overspill)} points since the sprint started.</>
          )}
        </>
      }
      table={{
        columns: ["Day", "Remaining", "Ideal"],
        rows: burndown.days.map((day) => [
          formatDayShort(day.day),
          day.remaining_points === null ? "-" : formatPoints(day.remaining_points),
          formatPoints(day.ideal_points),
        ]),
      }}
      legend={
        <Legend
          variant="line"
          items={[
            { label: "Remaining", color: rampStep(3) },
            { label: "Ideal", color: CONTEXT },
          ]}
        />
      }
    >
      <Lines
        unit="pts"
        labels={burndown.days.map((day) => formatDayShort(day.day))}
        format={formatPoints}
        series={[
          {
            key: "ideal",
            label: "Ideal",
            color: CONTEXT,
            reference: true,
            values: burndown.days.map((day) => day.ideal_points),
          },
          {
            key: "remaining",
            label: "Remaining",
            color: rampStep(3),
            area: true,
            values: burndown.days.map((day) => day.remaining_points),
          },
        ]}
      />
    </ChartCard>
  );
}

/** What each sprint promised against what it delivered. */
function VelocityCard({ data }: { data: ProjectInsights }) {
  const empty = data.velocity.length === 0;
  return (
    <ChartCard
      title="Velocity"
      note={
        <>
          Committed at the start of each sprint against points actually finished. Planned sprints
          are left out; they have no commitment yet.
          {data.velocity[data.velocity.length - 1]?.status === "active" && (
            <> The last bar is the sprint still running, so it is short by definition.</>
          )}
        </>
      }
      empty={empty ? "No sprint has run yet." : undefined}
      table={{
        columns: ["Sprint", "Committed", "Delivered", "Tasks done"],
        rows: data.velocity.map((point) => [
          point.name,
          formatPoints(point.committed_points),
          formatPoints(point.completed_points),
          point.completed_tasks,
        ]),
      }}
      legend={
        <Legend
          items={[
            { label: "Committed", color: rampStep(0) },
            { label: "Delivered", color: rampStep(4) },
          ]}
        />
      }
    >
      <Columns
        unit="pts"
        format={formatPoints}
        labels={data.velocity.map((point) => point.name)}
        series={[
          {
            key: "committed",
            label: "Committed",
            color: rampStep(0),
            values: data.velocity.map((point) => point.committed_points),
          },
          {
            key: "delivered",
            label: "Delivered",
            color: rampStep(4),
            values: data.velocity.map((point) => point.completed_points),
          },
        ]}
      />
    </ChartCard>
  );
}

/** Intake against throughput: is the backlog growing or shrinking? */
function FlowCard({ data }: { data: ProjectInsights }) {
  return (
    <ChartCard
      title="Raised vs finished"
      note="Cards opened and closed each week. Weeks where the pale line runs above the amber one are weeks the backlog grew. Always project-wide."
      table={{
        columns: ["Week of", "Raised", "Finished"],
        rows: data.trend.map((point) => [
          formatDayShort(point.week_start),
          point.created,
          point.completed,
        ]),
      }}
      legend={
        <Legend
          variant="line"
          items={[
            { label: "Finished", color: rampStep(3) },
            { label: "Raised", color: CONTEXT },
          ]}
        />
      }
    >
      <Lines
        unit="tasks"
        format={(value) => String(Math.round(value))}
        labels={data.trend.map((point) => formatDayShort(point.week_start))}
        series={[
          {
            key: "created",
            label: "Raised",
            color: CONTEXT,
            values: data.trend.map((point) => point.created),
          },
          {
            key: "completed",
            label: "Finished",
            color: rampStep(3),
            area: true,
            values: data.trend.map((point) => point.completed),
          },
        ]}
      />
    </ChartCard>
  );
}

/** Nominal categories: one hue, length carries the whole message. */
function TypeCard({ data }: { data: ProjectInsights }) {
  const rows: BarRow[] = data.by_type
    .filter((slice) => slice.task_count > 0)
    .map((slice) => ({
      key: slice.type,
      label: slice.label,
      sublabel: slice.done_count ? `${slice.done_count} done` : undefined,
      segments: [{ key: "count", label: "tasks", value: slice.task_count, color: rampStep(2) }],
    }));

  return (
    <ChartCard
      title="Work by type"
      note="Types have no natural order, so they share one colour and the bar length does the talking. A bug-heavy board is a board paying down quality."
      empty={rows.length === 0 ? "No tasks yet." : undefined}
      table={{
        columns: ["Type", "Tasks", "Done"],
        rows: data.by_type.map((slice) => [slice.label, slice.task_count, slice.done_count]),
      }}
    >
      <Bars rows={rows} unit="tasks" />
    </ChartCard>
  );
}

/** How long a card takes once someone actually starts it. */
function CycleCard({ data }: { data: ProjectInsights }) {
  const total = data.cycle_time.reduce((sum, bucket) => sum + bucket.task_count, 0);
  return (
    <ChartCard
      title="Cycle time"
      note="Days from first move into an in-progress column to done, for the last 90 days. A long tail means work sits half-finished."
      empty={total === 0 ? "Nothing has been finished in the last 90 days." : undefined}
      table={{
        columns: ["Duration", "Tasks"],
        rows: data.cycle_time.map((bucket) => [bucket.label, bucket.task_count]),
      }}
    >
      <Columns
        unit="tasks"
        format={(value) => String(Math.round(value))}
        labels={data.cycle_time.map((bucket) => bucket.label)}
        series={[
          {
            key: "tasks",
            label: "Tasks",
            color: rampStep(2),
            values: data.cycle_time.map((bucket) => bucket.task_count),
          },
        ]}
      />
    </ChartCard>
  );
}

/** Who is carrying what, including the work nobody has picked up. */
function TeamCard({ data }: { data: ProjectInsights }) {
  const rows: BarRow[] = data.by_assignee.map((person) => ({
    key: person.user_id ?? "unassigned",
    label: person.full_name,
    sublabel: person.overdue_count ? `${person.overdue_count} overdue` : undefined,
    segments: [
      { key: "todo", label: "To do", value: person.todo_count, color: CATEGORY_COLORS[0] },
      {
        key: "doing",
        label: "In progress",
        value: person.in_progress_count,
        color: CATEGORY_COLORS[1],
      },
      { key: "done", label: "Done", value: person.done_count, color: CATEGORY_COLORS[2] },
    ],
  }));

  return (
    <ChartCard
      title="Team load"
      wide
      note="A card with two assignees counts for both, so these bars are not meant to sum to the project total. Unassigned is a row on purpose."
      empty={rows.length === 0 ? "Nothing is assigned yet." : undefined}
      table={{
        columns: ["Person", "To do", "In progress", "Done", "Overdue", "Open points"],
        rows: data.by_assignee.map((person) => [
          person.full_name,
          person.todo_count,
          person.in_progress_count,
          person.done_count,
          person.overdue_count,
          formatPoints(person.points),
        ]),
      }}
      legend={
        <Legend
          items={[
            { label: "To do", color: CATEGORY_COLORS[0] },
            { label: "In progress", color: CATEGORY_COLORS[1] },
            { label: "Done", color: CATEGORY_COLORS[2] },
          ]}
        />
      }
    >
      <Bars rows={rows} unit="tasks" />
    </ChartCard>
  );
}

/** Scope, and how much of each piece of it is finished. */
function EpicCard({ data }: { data: ProjectInsights }) {
  const rows: BarRow[] = data.by_epic.map((epic) => ({
    key: epic.epic_id ?? "none",
    label: epic.name,
    sublabel: epic.epic_id ? epic.key : "ungrouped",
    valueLabel: `${epic.done_count}/${epic.task_count}`,
    segments: [
      { key: "done", label: "Done", value: epic.done_count, color: rampStep(4) },
      {
        key: "left",
        label: "Remaining",
        value: epic.task_count - epic.done_count,
        color: rampStep(0),
      },
    ],
  }));

  return (
    <ChartCard
      title="Epic progress"
      note="Each bar is one epic's whole scope; the dark part is finished. Bar length is the epic's size, so a long pale bar is the one to worry about."
      empty={rows.length === 0 ? "No epics yet." : undefined}
      table={{
        columns: ["Epic", "Done", "Tasks", "Points done", "Points"],
        rows: data.by_epic.map((epic) => [
          epic.name,
          epic.done_count,
          epic.task_count,
          formatPoints(epic.done_points),
          formatPoints(epic.points),
        ]),
      }}
      legend={
        <Legend
          items={[
            { label: "Done", color: rampStep(4) },
            { label: "Remaining", color: rampStep(0) },
          ]}
        />
      }
    >
      <Bars rows={rows} unit="tasks" />
    </ChartCard>
  );
}

/** A quarter of delivery at a glance. */
function ActivityCard({ data }: { data: ProjectInsights }) {
  const busiest = data.activity.reduce(
    (best, day) => (day.completed > best.completed ? day : best),
    data.activity[0] ?? { day: "", completed: 0 },
  );

  return (
    <ChartCard
      title="Completion rhythm"
      note="One cell per day for the last quarter, darker where more finished. Project-wide, whatever the filter above says."
      table={{
        columns: ["Day", "Finished"],
        rows: data.activity
          .filter((day) => day.completed > 0)
          .map((day) => [formatDayShort(day.day), day.completed]),
      }}
      footer={
        busiest.completed > 0 ? (
          <p className="chart-note" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
            Busiest day: {formatDayShort(busiest.day)} with {busiest.completed} finished.
          </p>
        ) : undefined
      }
    >
      <Heatmap days={data.activity} unit="finished" />
    </ChartCard>
  );
}
