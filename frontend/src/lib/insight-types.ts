/**
 * Insights types. Mirrors `app/schemas/analytics.py`.
 *
 * Points arrive as `number` here, not the `string` the rest of the API uses for
 * decimals, see the note at the top of the Python module for why the two
 * differ.
 */

import type { SprintStatus, StateCategory, TaskPriority, TaskType } from "./pm-types";

export interface InsightsSummary {
  total_tasks: number;
  done_tasks: number;
  in_progress_tasks: number;
  todo_tasks: number;
  backlog_tasks: number;
  blocked_tasks: number;
  overdue_tasks: number;
  due_soon_tasks: number;
  unestimated_tasks: number;
  unassigned_tasks: number;
  total_points: number;
  done_points: number;
  completed_last_7: number;
  completed_prior_7: number;
  created_last_7: number;
  median_cycle_days: number | null;
  median_lead_days: number | null;
  weekly_throughput: number;
}

export interface StateSlice {
  state_id: string;
  name: string;
  category: StateCategory;
  color: string;
  position: number;
  task_count: number;
  points: number;
}

export interface CategorySlice {
  category: StateCategory;
  label: string;
  task_count: number;
  points: number;
}

export interface TypeSlice {
  type: TaskType;
  label: string;
  task_count: number;
  done_count: number;
}

export interface PrioritySlice {
  priority: TaskPriority;
  label: string;
  task_count: number;
  done_count: number;
  overdue_count: number;
}

export interface AssigneeLoad {
  user_id: string | null;
  full_name: string;
  todo_count: number;
  in_progress_count: number;
  done_count: number;
  overdue_count: number;
  points: number;
}

export interface EpicSlice {
  epic_id: string | null;
  key: string;
  name: string;
  color: string;
  task_count: number;
  done_count: number;
  points: number;
  done_points: number;
}

export interface VelocityPoint {
  sprint_id: string;
  name: string;
  status: SprintStatus;
  committed_points: number;
  completed_points: number;
  committed_tasks: number;
  completed_tasks: number;
  ended_on: string | null;
}

export interface BurndownPoint {
  day: string;
  /** Null after today: the actual line stops at the present. */
  remaining_points: number | null;
  remaining_tasks: number | null;
  ideal_points: number;
}

export interface Burndown {
  sprint_id: string;
  sprint_name: string;
  status: SprintStatus;
  start_day: string;
  end_day: string;
  committed_points: number;
  scope_points: number;
  days: BurndownPoint[];
}

export interface TrendPoint {
  week_start: string;
  created: number;
  completed: number;
}

export interface ActivityDay {
  day: string;
  completed: number;
}

export interface CycleBucket {
  label: string;
  task_count: number;
}

export interface ProjectInsights {
  project_id: string;
  generated_at: string;
  summary: InsightsSummary;
  by_state: StateSlice[];
  by_category: CategorySlice[];
  by_type: TypeSlice[];
  by_priority: PrioritySlice[];
  by_assignee: AssigneeLoad[];
  by_epic: EpicSlice[];
  velocity: VelocityPoint[];
  burndown: Burndown | null;
  trend: TrendPoint[];
  activity: ActivityDay[];
  cycle_time: CycleBucket[];
}