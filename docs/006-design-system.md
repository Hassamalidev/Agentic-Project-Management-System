# Design system — Spiced chai

The first interface worked but looked machine-made: a stock blue accent, grey
cards floating on grey, unicode glyphs standing in for icons, and system-ui
everywhere. This records what changed and why, so the next person extending it
makes choices that land in the same place.

---

## The palette

Four brand colours, used exactly as given:

| | Hex | Role |
|---|---|---|
| Cream | `#FDFBD4` | The warm end of the paper ramp and the highlight tint |
| Amber | `#D47E30` | The single accent. Fills, never text |
| Cinnamon | `#8D5A2B` | Secondary marks, project keys, links |
| Clove | `#825E34` | Tertiary, hover borders, muted brand moments |

Four colours cannot carry an interface. Text, borders, disabled states, success
and danger all need values that are not in the set. Rather than borrowing a
generic grey ramp — which is exactly what makes a palette look bolted on — every
neutral is a **warm brown pulled toward cream**, and the semantics are a warm
brick and a warm olive. There is no cold grey anywhere in `tokens.css`.

### The contrast decisions

These are the ones worth knowing before changing anything:

- **Amber on cream is ~3:1.** Fine for fills, icons and large type. Never body
  text. So amber is always a background.
- **Espresso `#241A10` on amber is 5.3:1** — passes AA. Primary buttons are
  therefore dark text on amber, not white on orange. This single choice does
  more than any other to stop the palette reading as a stock accent colour.
- **Cinnamon and clove are dark enough to take cream text** (5.7:1), so they
  carry the project-key chips and avatar tones.

### Dark mode

Espresso, not charcoal: `#16100A` through `#2A2013`. The amber lifts to
`#E08A3C` to hold contrast against a dark ground. Three states — an explicit
choice stamps `data-theme` on the root and wins over the media query in both
directions; the default stamps nothing and follows the OS.

---

## Typography

| Face | Used for | Why |
|---|---|---|
| **Fraunces Variable** | Page titles, stat figures, empty-state headings | A warm serif gives a page shape before any colour is applied. The `opsz` axis keeps it readable small and characterful large |
| **Instrument Sans** | Everything in the interface | Compact, neutral, and not the default anyone reaches for |
| **JetBrains Mono** | Task keys, identifiers, diffs, counts | Tabular figures line up in columns; a key like `PAY-42` reads as an identifier rather than prose |

Small all-caps labels with `0.09em` tracking sit above every data group. Applying
that consistently is a surprising amount of why a dense screen still scans.

### Fonts are self-hosted, and that is a correctness fix

They were loaded from the Google Fonts CDN at first. That turned out to be an
availability bug, not a preference: **a stylesheet in `<head>` blocks script
execution**, so when `fonts.googleapis.com` was slow the module script never ran
and the application did not mount at all. The fallback stacks never helped,
because there was nothing rendered to fall back *in*.

`@fontsource` packages now ship the files from our own origin — nothing to be
slow, nothing to be blocked, no third-party request on page load, and one less
hop between a cold Render instance and a first paint. Only latin subsets and the
weights actually used are imported (~160 KB total, cached).

---

## Three rules that hold the look together

1. **Structure comes from hairlines and tint, not drop shadows.** A shadow
   appears only on things that genuinely float: the task drawer, the command
   palette, a dragged card. Everything else sits flat on paper. Uniform card
   shadows are the single strongest "generated" tell.
2. **Type does the hierarchy.** Size, weight and family carry the structure, so
   colour stays free to mean something.
3. **Amber marks the one thing you are meant to act on.** Used sparingly enough
   to keep meaning. If two amber things are on screen, one is probably wrong.

Colour is reserved for the two facts that change a decision on a board:
**urgency** and **blockage**. Everything else is ink and paper.

### The colour budget, and how it was blown

The first pass broke its own rule. Every task type got a hue (green story, red
bug, purple chore), the seed data used Tailwind colours that were not in the
palette at all (`#2563eb` projects, `#7c3aed` epics, a red/purple/orange label
trio), and each column carried both a coloured dot *and* a coloured category
chip. One board showed seven competing hues, and the `blocked` badge — the one
mark that should stop you — was quieter than a `tech-debt` label.

What changed:

| | Before | Now |
|---|---|---|
| Task type | Five hues | Monochrome. The silhouettes already differ |
| Priority | Amber for high, red for urgent | Only urgent is coloured |
| Labels | Saturated fill | Neutral chip with a 6px colour dot |
| Column | Dot **and** category chip | Dot only; the chip repeated the column name |
| Seeded colours | Tailwind blue / purple / green | `app/palette.py`, nine warm swatches |

**Every colour the system assigns now comes from `backend/app/palette.py`.** If
you are about to write a hex literal in a model default, a seeder or a
component, that is the sign it belongs there instead.

One subtlety that cost a debugging cycle: changing `server_default` on a
SQLAlchemy model does **not** change the database. Postgres keeps the `DEFAULT`
the column was created with, so new rows kept coming out blue until the
migration issued `ALTER COLUMN ... SET DEFAULT` explicitly.

---

## Icons

A 24px grid at 1.6 stroke, in `components/Icon.tsx`. These replaced unicode
glyphs (`◇ ● ▣`), which render at whatever weight and baseline the system font
decides and so never quite align with adjacent text — most of why an interface
built from them looks approximate. Real paths sit on the baseline and take
`currentColor`.

The set is deliberately small. Adding one is cheap; carrying unused ones is not.

## Avatars

Tone is a stable hash of the person's name into a six-step warm ramp, so the
same person is the same colour everywhere and a row of assignees is
distinguishable at a glance. Six identical accent-coloured circles carry no
information.

---

## What was added along with the redesign

| | |
|---|---|
| **Command palette** (`⌘K` / `Ctrl-K`, or `/`) | Searches tasks and projects against the API, so results respect the caller's scope for free — there is no separate index to keep in step with permissions. Debounced and aborted per keystroke |
| **My work** | The new landing page. Open tasks grouped into blocked / overdue / in progress / up next. The permission inspector moved to `/access`, which is a better home for a debugging view |
| **Toasts** | Replaced the per-page inline banner. Errors do not auto-dismiss — losing a failure message after four seconds turns it into a mystery |
| **Theme control** | Light / dark / system, applied before first paint by an inline script so a dark reload never flashes cream |
| **Breadcrumbs & grouped nav** | Sections collapse entirely when a role can reach none of their items |
| **Locked cards** | A card the viewer cannot move is drawn dashed rather than identical to one they can |

---

## Extending it

- Reach for a token, never a literal. If a value is missing, add it to
  `tokens.css` in both themes rather than hard-coding a hex in a component.
- New status colours belong in the warm family, and should come from
  `app/palette.py` rather than being invented. A stock `#22c55e` green will look
  imported from another product.
- Before adding a colour to a card, ask what decision it changes. If the answer
  is "none", it is decoration competing with the marks that do.
- Before adding a shadow, ask whether the element genuinely floats above the
  page. It usually does not.
- Check contrast for any new colour carrying text. The amber rule generalises:
  mid-tone brand colours are fills.

Files: `src/styles/fonts.css` → `tokens.css` → `app.css` → `delivery.css`, in
that import order.
