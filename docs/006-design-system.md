# Design system: Spiced chai

The first interface worked but looked machine-made: a stock blue accent, grey
cards floating on grey, unicode glyphs standing in for icons, and system-ui
everywhere. This records what changed and why, so the next person extending it
makes choices that land in the same place.

---

## The palette

Four brand colours, used exactly as given:

| | Hex | Role |
|---|---|---|
| Cream | `#FDFBD4` | Highlight tint and the warm end of the amber family |
| Amber | `#D47E30` | The single accent. Fills, never text |
| Cinnamon | `#8D5A2B` | Secondary marks, project keys, links |
| Clove | `#825E34` | Tertiary, hover borders, muted brand moments |

Four colours cannot carry an interface. Text, borders, disabled states, success
and danger all need values that are not in the set, and borrowing a generic grey
ramp for them is exactly what makes a palette look bolted on. So every **ink**
is a warm brown, and the semantics are a warm brick and a warm olive.

**Surfaces are the exception, and it was a correction.** The first pass ran
cream all the way up: a `#FFFDF5` page, `#F2EAD2` tints, `#E6DCBE` borders. Four
warm colours on warm paper with warm borders meant everything competed, and the
whole interface read yellow rather than warm. The paper is now a near-white
(`#FCFCFA`), cards are plain white, and the borders are a warm grey. The warmth
lives in the ink and the accents, where it is doing work, and every colour that
carries meaning holds or improves its contrast against white: ink 17.1:1,
ink-muted 6.4:1, amber 3.1:1, danger 6.5:1.

### The contrast decisions

These are the ones worth knowing before changing anything:

- **Amber on cream is ~3:1.** Fine for fills, icons and large type. Never body
  text. So amber is always a background.
- **Espresso `#241A10` on amber is 5.3:1**: passes AA. Primary buttons are
  therefore dark text on amber, not white on orange. This single choice does
  more than any other to stop the palette reading as a stock accent colour.
- **Cinnamon and clove are dark enough to take cream text** (5.7:1), so they
  carry the project-key chips and avatar tones.

### Dark mode

Espresso, not charcoal: `#16100A` through `#2A2013`. The amber lifts to
`#E08A3C` to hold contrast against a dark ground.

**Light is the default.** Following the OS was the first pass, and it meant a
visitor whose machine happened to be dark met a dark product without ever asking
for one. Which ground the app opens on is a decision worth making rather than
inheriting. All three states survive in the toggle: light and dark stamp
`data-theme` on the root and win over the media query in both directions, and
"match system" stamps nothing and follows the OS as it changes through the day.

The stored key is versioned (`pm.theme.v2`) because the old one was written on
every mount. A browser that had merely visited under the previous default had
`"system"` stored, and would have gone on opening dark; ignoring the old key
once is what lets the new default reach the people it was changed for.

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

`@fontsource` packages now ship the files from our own origin; nothing to be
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
chip. One board showed seven competing hues, and the `blocked` badge (the one
mark that should stop you) was quieter than a `tech-debt` label.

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

## Charts: where the palette stops working

The Insights tab needed a second, related decision. The board's column ramp
(sand → stone → clay → cinnamon → olive) reads as one warm pipeline when each
colour sits next to its own label. Inside a chart it falls apart, and not as a
matter of taste. Run the swatches through the colour-blindness checks against
the card they are drawn on:

```
clay #b0703a  ↔  olive #6f7a3f     ΔE 0.9  under protanopia
clay #b0703a  ↔  stone #8d7a58     ΔE 6.3  under normal vision
```

A red-green colourblind reader cannot separate an "In Progress" slice from a
"Done" one *at all*. A reader with full colour vision struggles with the pair
beside it. Four of the nine swatches also sit under the chroma floor, meaning
they read as grey rather than as an identity.

Adding new hues was not an option: that is the budget above, blown again. The
way out was to notice that almost nothing on the tab is *nominal*. To do → in
progress → done is ordered. Lowest → urgent is ordered. Week 1 → week 12 is
ordered. Ordered scales do not need hue at all: they need **lightness**, which
survives every form of colour blindness, greyscale printing and
`forced-colors`.

So the charts use one ramp, and it was computed rather than picked: the brand
amber's own hue (OKLCH 58.5°, the hue of `#D47E30`) sampled at even lightness
intervals, chroma capped near the brand's so it reads spiced rather than neon:

| | Steps, least → most |
|---|---|
| **Light** | `#eca66e` `#dd8e4d` `#cb782c` `#b16620` `#97571c` |
| **Dark** | `#724012` `#8b4f17` `#a65f1b` `#c06f25` `#d88235` |

Both pass the ordinal checks against the card surface: monotone lightness,
adjacent ΔL ≥ 0.065, a single hue (spread 1°), and a pale end that still clears
the card at 2.03:1 light / 2.08:1 dark. `--chart-1` is always the *least* end
and `--chart-5` the *most*; dark mode swaps which hex is which so "more" always
means "more contrast against the page".

Three consequences worth knowing before changing anything there:

- **Nominal categories get one colour, not five.** Task types have no order, so
  every bar in "Work by type" is the same step and the bar *length* carries the
  whole message. Colouring them by value would spend the identity channel
  restating what the length already says.
- **Two series means two shades of one hue,** never two hues: committed
  against delivered, done against remaining. A third series would need a
  categorical palette this system deliberately does not have; the answer is a
  second chart.
- **The pale end is below 3:1, and that is only legal because every panel has a
  table view.** The `Table` toggle on each card is a requirement, not a
  convenience. Do not ship a panel without one.

Status colours (`--ok`, `--warn`, `--danger`) stay reserved for state and are
never borrowed as a series colour. The de-emphasis series (the burndown's ideal
line, the intake line) uses `--ink-faint`, which clears 3:1 in both themes.

---

## Icons

A 24px grid at 1.6 stroke, in `components/Icon.tsx`. These replaced unicode
glyphs (`◇ ● ▣`), which render at whatever weight and baseline the system font
decides and so never quite align with adjacent text, which is most of why an
interface built from them looks approximate. Real paths sit on the baseline and take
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
| **Command palette** (`⌘K` / `Ctrl-K`, or `/`) | Searches tasks and projects against the API, so results respect the caller's scope for free; there is no separate index to keep in step with permissions. Debounced and aborted per keystroke |
| **My work** | The new landing page. Open tasks grouped into blocked / overdue / in progress / up next. The permission inspector moved to `/access`, which is a better home for a debugging view |
| **Toasts** | Replaced the per-page inline banner. Errors do not auto-dismiss; losing a failure message after four seconds turns it into a mystery |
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

- Chart colours come from `--chart-1..5` in `styles/charts.css`, never from
  `app/palette.py` and never from a literal. If a chart seems to need a sixth
  colour, it needs fewer series or a second chart.

Files: `src/styles/fonts.css` → `tokens.css` → `app.css` → `delivery.css` →
`charts.css`, in that import order.
