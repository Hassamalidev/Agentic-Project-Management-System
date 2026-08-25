/**
 * Kanban board with drag and drop (dnd-kit).
 *
 * `react-beautiful-dnd` is archived; dnd-kit is the maintained successor and
 * ships keyboard sensors, so a card can be moved without a mouse.
 *
 * Moves are optimistic: the card is repositioned locally the moment it is
 * dropped, then the server is told. If the request fails the previous board is
 * restored and the reason is shown. On Render's free tier a request can take a
 * second or more after a cold start, and a board that froze on every drag would
 * be unusable.
 *
 * The server is sent the two *neighbours* rather than an index, so a concurrent
 * move by a teammate reorders the card instead of landing it somewhere random.
 */

import { useMemo, useState } from "react";
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useDroppable } from "@dnd-kit/core";
import type { Board as BoardData, Task } from "@/lib/pm-types";
import { TaskCard } from "./TaskCard";
import { trimPoints } from "./Avatar";
import { Icon } from "./Icon";

export interface MovePayload {
  taskId: string;
  stateId: string;
  previousTaskId: string | null;
  nextTaskId: string | null;
}

interface BoardProps {
  board: BoardData;
  /**
   * Per-card, not board-wide. A Developer holds `task:update` at `assigned`
   * scope, so they may drag their own cards but not a teammate's. Deciding
   * this per card means the UI never offers a drag the server would refuse.
   */
  canMoveTask: (task: Task) => boolean;
  onMove: (payload: MovePayload) => void;
  onOpenTask: (taskId: string) => void;
  movingTaskId?: string | null;
}

export function Board({ board, canMoveTask, onMove, onOpenTask, movingTaskId }: BoardProps) {
  const [dragging, setDragging] = useState<Task | null>(null);

  const sensors = useSensors(
    // A small activation distance so a click to open a card is not swallowed
    // by the drag sensor.
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const tasksById = useMemo(() => {
    const map = new Map<string, Task>();
    for (const column of board.columns) {
      for (const task of column.tasks) map.set(task.id, task);
    }
    return map;
  }, [board]);

  function handleDragStart(event: DragStartEvent) {
    const task = tasksById.get(String(event.active.id));
    if (task) setDragging(task);
  }

  function handleDragEnd(event: DragEndEvent) {
    setDragging(null);
    const { active, over } = event;
    if (!over) return;

    const taskId = String(active.id);
    const task = tasksById.get(taskId);
    if (!task || !canMoveTask(task)) return;

    // `over` is either a column (dropped on empty space) or another card.
    const overId = String(over.id);
    const overColumn = board.columns.find((c) => c.state.id === overId);
    const overTask = tasksById.get(overId);

    const targetStateId = overColumn ? overColumn.state.id : overTask?.state_id;
    if (!targetStateId) return;

    const column = board.columns.find((c) => c.state.id === targetStateId);
    if (!column) return;

    // Work out the neighbours at the drop point, excluding the card being moved
    // so it is not treated as its own neighbour.
    const siblings = column.tasks.filter((t) => t.id !== taskId);
    let index = siblings.length;
    if (overTask && overTask.id !== taskId) {
      const overIndex = siblings.findIndex((t) => t.id === overTask.id);
      if (overIndex !== -1) {
        // Dropping onto a card from above inserts before it, from below after.
        const fromSameColumn = task.state_id === targetStateId;
        const currentIndex = column.tasks.findIndex((t) => t.id === taskId);
        index =
          fromSameColumn && currentIndex !== -1 && currentIndex < overIndex
            ? overIndex + 1
            : overIndex;
      }
    }

    const previous = index > 0 ? siblings[index - 1] : null;
    const next = index < siblings.length ? siblings[index] : null;

    if (task.state_id === targetStateId && previous?.id === undefined && next?.id === task.id) {
      return; // no-op
    }

    onMove({
      taskId,
      stateId: targetStateId,
      previousTaskId: previous?.id ?? null,
      nextTaskId: next?.id ?? null,
    });
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCorners}
      onDragStart={handleDragStart}
      onDragEnd={handleDragEnd}
      onDragCancel={() => setDragging(null)}
    >
      <div className="board">
        {board.columns.map((column) => (
          <Column
            key={column.state.id}
            id={column.state.id}
            name={column.state.name}
            color={column.state.color}
            count={column.task_count}
            points={column.total_points}
            wipLimit={column.state.wip_limit}
            overLimit={column.over_wip_limit}
            category={column.state.category}
          >
            <SortableContext
              items={column.tasks.map((t) => t.id)}
              strategy={verticalListSortingStrategy}
            >
              {column.tasks.map((task) => (
                <SortableCard
                  key={task.id}
                  task={task}
                  canMove={canMoveTask(task)}
                  onOpen={onOpenTask}
                  pending={movingTaskId === task.id}
                  locked={!canMoveTask(task)}
                />
              ))}
            </SortableContext>
            {column.tasks.length === 0 && <p className="column-empty muted">Nothing here</p>}
          </Column>
        ))}
      </div>

      {/* Rendered outside the columns so the dragged card follows the cursor
          without being clipped by the column's own scroll container. */}
      <DragOverlay>
        {dragging ? <TaskCard task={dragging} dragging /> : null}
      </DragOverlay>
    </DndContext>
  );
}

function Column({
  id,
  name,
  color,
  count,
  points,
  wipLimit,
  overLimit,
  category,
  children,
}: {
  id: string;
  name: string;
  color: string;
  count: number;
  points: string | null;
  wipLimit: number | null;
  overLimit: boolean;
  category: string;
  children: React.ReactNode;
}) {
  const { setNodeRef, isOver } = useDroppable({ id });
  return (
    <section
      ref={setNodeRef}
      className={`board-column${isOver ? " is-over" : ""}${overLimit ? " over-wip" : ""}`}
    >
      <header className="column-head" title={`${name} — counts as ${category.replace(/_/g, " ")}`}>
        <span className="column-dot" style={{ background: color }} aria-hidden />
        <h3>{name}</h3>
        <span className="column-count">
          {count}
          {wipLimit ? ` / ${wipLimit}` : ""}
        </span>
      </header>
      <div className="column-meta muted">
        {/* The category chip said "in progress" underneath a column already
            headed "In Progress". The dot colour carries it now, and the title
            spells it out for anyone who renamed the column to something less
            obvious. */}
        {points && <span>{trimPoints(points)} pts</span>}
        {overLimit && (
          <span className="badge badge-warn" title="Work-in-progress limit exceeded">
            <Icon name="alert" size={10} />
            over WIP
          </span>
        )}
      </div>
      <div className="column-body">{children}</div>
    </section>
  );
}

function SortableCard({
  task,
  canMove,
  onOpen,
  pending,
  locked = false,
}: {
  task: Task;
  canMove: boolean;
  onOpen: (id: string) => void;
  pending: boolean;
  locked?: boolean;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: task.id,
    disabled: !canMove,
  });

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.4 : pending ? 0.6 : 1,
  };

  // dnd-kit sets aria-disabled="true" when sorting is disabled. On a card that
  // is still clickable that is simply wrong - assistive tech would announce it
  // as disabled, and it blocks activation. A card the user cannot drag is not a
  // disabled control, so the drag attributes are only applied when it is
  // actually draggable.
  const dragProps = canMove ? { ...attributes, ...listeners } : {};

  return (
    <div ref={setNodeRef} style={style} {...dragProps}>
      <TaskCard task={task} onOpen={onOpen} draggable={canMove} locked={locked} />
    </div>
  );
}
