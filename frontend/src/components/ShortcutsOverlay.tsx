/**
 * Keyboard shortcut reference, opened with `?`.
 *
 * Shortcuts nobody can discover are shortcuts nobody uses, and a help sheet is
 * cheaper than teaching them one at a time. This is the single place they are
 * listed, so a binding added to the shell without an entry here is visibly
 * missing rather than quietly undocumented.
 */

import { useEffect } from "react";
import { Icon } from "./Icon";

interface Shortcut {
  keys: string[];
  label: string;
}

const GROUPS: { title: string; items: Shortcut[] }[] = [
  {
    title: "Anywhere",
    items: [
      { keys: ["⌘", "K"], label: "Search tasks and projects, or jump to a page" },
      { keys: ["/"], label: "Same, without the modifier" },
      { keys: ["?"], label: "This help" },
      { keys: ["g", "w"], label: "Go to My work" },
      { keys: ["g", "p"], label: "Go to Projects" },
      { keys: ["Esc"], label: "Close whatever is open" },
    ],
  },
  {
    title: "Command palette",
    items: [
      { keys: ["↑", "↓"], label: "Move through results" },
      { keys: ["↵"], label: "Open the highlighted result" },
    ],
  },
  {
    title: "Board",
    items: [
      { keys: ["Space"], label: "Pick up the focused card" },
      { keys: ["↑", "↓", "←", "→"], label: "Move a picked-up card between columns" },
      { keys: ["↵"], label: "Open the focused card" },
    ],
  },
];

export function ShortcutsOverlay({ open, onClose }: { open: boolean; onClose: () => void }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="palette-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="shortcuts" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts">
        <header className="shortcuts-head">
          <span className="shortcuts-title">
            <Icon name="keyboard" size={16} />
            Keyboard shortcuts
          </span>
          <button className="icon-button" onClick={onClose} aria-label="Close">
            <Icon name="x" size={15} />
          </button>
        </header>

        <div className="shortcuts-body">
          {GROUPS.map((group) => (
            <section key={group.title}>
              <h3>{group.title}</h3>
              <dl>
                {group.items.map((item) => (
                  <div key={item.label} className="shortcut-row">
                    <dt>
                      {item.keys.map((key) => (
                        <span key={key} className="kbd">
                          {key}
                        </span>
                      ))}
                    </dt>
                    <dd>{item.label}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>

        <footer className="shortcuts-foot muted">
          The board shortcuts come from the drag-and-drop library, so a card can be moved
          without a mouse.
        </footer>
      </div>
    </div>
  );
}
