/** Phase 2 types: projects, planning and delivery. Mirrors the backend schemas. */

import type { UserStatus } from "./types";

export type ProjectStatus = "planning" | "active" | "on_hold" | "completed" | "archived";
export type StateCategory = "todo" | "in_progress" | "done";
export type TaskType = "task" | "bug" | "story" | "chore" | "spike";
export type TaskPriority = "lowest" | "low" | "medium" | "high" | "urgent";
export type EpicStatus = "open" | "in_progress" | "done" | "cancelled";
export type SprintStatus = "planned" | "active" | "completed";
export type DependencyType = "blocks" | "relates_to" | "duplicates";

export interface MemberSummary {
  user_id: string;
  full_name: string;
  email: string;
  job_title: string | null;
  avatar_url: string | null;
  added_at: string | null;
  /** Account status, so the team list can flag unaccepted invitations. */
  status: UserStatus;
}

export interface WorkflowState {
  id: string;
  project_id: string;
  slug: string;
  name: string;
  category: StateCategory;
  position: number;
  color: string;
  wip_limit: number | null;
}

export interface Project {
  id: string;
  organization_id: string;
  key: string;
  name: string;
  description: string | null;
  status: ProjectStatus;
  lead_user_id: string | null;
  client_name: string | null;
  start_date: string | null;
  target_date: string | null;
  color: string;
  archived_at: string | null;
  created_at: string;
}

export interface ProjectDetail extends Project {
  members: MemberSummary[];
  states: WorkflowState[];
  lead: MemberSummary | null;
  task_count: number;
  open_task_count: number;
  is_member: boolean;
}

export interface Epic {
  id: string;
  project_id: string;
  key: string;
  name: string;
  description: string | null;
  status: EpicStatus;
  color: string;
  start_date: string | null;
  target_date: string | null;
  owner_user_id: string | null;
  position: number;
  created_at: string;
}

export interface EpicProgress extends Epic {
  task_count: number;
  done_task_count: number;
  total_points: string | null;
  done_points: string | null;
}

export interface Sprint {
  id: string;
  project_id: string;
  name: string;
  goal: string | null;
  status: SprintStatus;
  start_date: string | null;
  end_date: string | null;
  started_at: string | null;
  completed_at: string | null;
  committed_points: number | null;
  committed_task_count: number | null;
  created_at: string;
}

export interface SprintStats extends Sprint {
  task_count: number;
  done_task_count: number;
  total_points: string | null;
  done_points: string | null;
}

export interface AssigneeSummary {
  user_id: string;
  full_name: string;
  email: string;
  avatar_url: string | null;
}

export interface Label {
  id: string;
  project_id: string;
  name: string;
  color: string;
}

export interface Task {
  id: string;
  project_id: string;
  key: string;
  number: number;
  title: string;
  type: TaskType;
  priority: TaskPriority;
  state_id: string;
  state_slug: string;
  state_category: StateCategory;
  epic_id: string | null;
  sprint_id: string | null;
  parent_id: string | null;
  reporter_id: string | null;
  story_points: string | null;
  estimate_minutes: number | null;
  start_date: string | null;
  due_date: string | null;
  position: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  assignees: AssigneeSummary[];
  labels: Label[];
  subtask_count: number;
  done_subtask_count: number;
  blocked_by_count: number;
  is_blocked: boolean;
}

export interface DependencyLink {
  id: string;
  type: DependencyType;
  task_id: string;
  task_key: string;
  task_title: string;
  task_state: string;
  is_done: boolean;
}

export interface TaskDependencies {
  blocks: DependencyLink[];
  blocked_by: DependencyLink[];
  related: DependencyLink[];
}

export interface TaskDetail extends Task {
  description: string | null;
  epic: Epic | null;
  sprint: Sprint | null;
  subtasks: Task[];
  dependencies: TaskDependencies;
  /** Whether the server would accept an edit from this caller on this row. */
  can_edit: boolean;
}

export interface BoardColumn {
  state: WorkflowState;
  tasks: Task[];
  task_count: number;
  total_points: string | null;
  over_wip_limit: boolean;
}

export interface Board {
  project_id: string;
  sprint_id: string | null;
  columns: BoardColumn[];
  total_tasks: number;
}

export const PRIORITY_LABEL: Record<TaskPriority, string> = {
  urgent: "Urgent",
  high: "High",
  medium: "Medium",
  low: "Low",
  lowest: "Lowest",
};

export const TYPE_LABEL: Record<TaskType, string> = {
  task: "Task",
  bug: "Bug",
  story: "Story",
  chore: "Chore",
  spike: "Spike",
};

export const TYPE_GLYPH: Record<TaskType, string> = {
  task: "◇",
  bug: "●",
  story: "▣",
  chore: "▤",
  spike: "◈",
};
