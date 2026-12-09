# Design audit — 2026-12-09

Tools: the design-audit skill, a live walk of the app at 1440px and 375px in both themes, plus measured contrast and layout values.
Scope: visual only. Two functional problems are listed at the end for the build agent.

```
DESIGN AUDIT RESULTS

Overall Assessment: The colors already come from tokens and dark mode is properly designed rather than inverted, but
the screen that matters most (a finished session) hides the answer under every step of the process that produced it. Type and
radius have no scale: 31 different font sizes and 8 different corner radii.

────────────────────────────────────────────

PHASE 1 — Critical

- Session page / answer placement: the chair's Synthesis starts at y=5,798px on a 9,945px page (desktop) and about
  35 screens down on a 375px phone; the consensus banner never states the agreed answer itself → the answer goes
  directly under the header (Synthesis right after ResultBanner, open; consensus position as the banner headline),
  and the process sections (First Opinions, Rounds, Trajectory, Cost) start collapsed once the session has finished →
  the user came for the answer; everything else is evidence.
- Status pills: "cancelled" uses the danger color, the same as "failed", so a session the user stopped looks like an error;
  in light theme the success/danger/warning pills measure 3.32 / 3.91 / 3.29:1 (WCAG AA for small text is 4.5) →
  "cancelled" becomes a neutral pill, and the light theme's status colors are darkened → wrong signal, unreadable labels.
- Home / members table at 375px: the table scrolls sideways inside its own box and the Role column is cut to "defau" →
  at ≤600px each member becomes a stacked row (model full width; role, temperature and remove underneath) → the core
  input of the app is unusable on a phone.
- Session page / duplicate headings: "Round 1"+"ROUND 1", "Member trajectory"×2, "Cost & tokens"×2,
  "Synthesis" (section title plus inner h3) → one heading per section (CollapsibleSection's title only) → about 40px
  of noise per section, and the page reads as stuttering.
- Member trajectory excerpts: raw Markdown leaks in ("**Reasoning:** **Pros for…") while everything else renders
  Markdown → plain-text excerpts (strip Markdown syntax before truncating) → looks broken next to the rendered text.
- Session title: cut mid-word with no ellipsis ("…Pick exactly ON", "…in 2026: the M") because the stored title is the
  first 80 characters of the question → show the full question, clamped to 3 lines with an ellipsis → looks like a bug.
- Primary action hierarchy: the sidebar's "+ New council" (solid violet, top-left) outweighs "Convene the council"
  (normal size, bottom of a long form), and on the Home page it's a no-op → sidebar button becomes the secondary style;
  Convene becomes the single large primary → one primary action per screen.

Review: these change what the user sees first or make something look broken or unusable. Do them before anything cosmetic.

────────────────────────────────────────────

PHASE 2 — Refinement

- Type scale: 31 distinct font sizes (0.66rem–2rem, many 0.02rem apart; 0.66/0.7/0.72rem render under 11px) →
  6 tokens (xs/sm/base/md/lg/xl), with nothing under 0.75rem → calm, legible hierarchy.
- Radius scale: 8 values (4/6/8/10/12/14px, 50%, 999px) → 4 tokens (sm/md/lg/pill) → consistent components.
- Contrast: light --text-faint 3.14–3.51:1 and dark --text-faint 3.75:1 on surface-2, both used for dates and hints →
  new values ≥4.5:1 (below).
- Settings → Council form: every input starts at a different x (label widths vary) → a 2-column grid (labels fixed 14rem)
  → the form reads as one aligned block.
- ResultBanner nesting: banner → member card → bordered reason columns → bordered chips (4 levels of boxes) →
  remove the borders on the inner reason columns and peer-argument items, separating by spacing and one divider
  → less visual noise, same information.
- Home form grouping: a whole "Council options" fieldset for one checkbox, plus separate "Files" and "File mode"
  fieldsets → one "Options" fieldset (devil's advocate, files, file mode); file mode shown only once a file is attached
  (it has no effect without files) → 2 fewer boxes, shorter form.

Review: none of these break anything, but together they are the difference between "built by a developer" and "designed".
Tokens come first so the remaining items use them.

────────────────────────────────────────────

PHASE 3 — Polish

- Touch targets: 6 of 24 controls on the session page are under 32px on a phone ("?" info buttons about 20px, sidebar
  collapse "‹", theme toggle) → a hit area of at least 32px (36px for the toggle) → thumb-friendly.
- Mobile header: the logo wraps to 2 lines, and the collapsed sidebar card has about 24px of empty padding under its button →
  h1 at 1.1rem on ≤600px, zero bottom padding on the collapsed card → the question/answer moves up by about 80px.
- Iconography: the theme toggle uses text glyphs (☀/☾) that render differently on each OS → small inline SVG sun/moon
  icons matching the select chevron's 2px stroke.
- Cost formatting: "$0.0000" everywhere, even for free local models → "$0" when the cost is exactly 0, otherwise 4 decimals.
- Motion: `transition: all` on buttons, and no reduced-motion support → transition only color/background/border/shadow;
  a global `prefers-reduced-motion` rule turns animations off.

Review: the app already works. These make it feel finished on a phone and respectful of OS settings. Low risk.

────────────────────────────────────────────

DESIGN_SYSTEM UPDATES REQUIRED  (frontend/src/style.css is the design system)

- Type: --fs-xs .75rem · --fs-sm .85rem · --fs-base 1rem · --fs-md 1.1rem · --fs-lg 1.35rem · --fs-xl 1.75rem
- Radius: --radius-sm 6px · --radius 8px · --radius-lg 12px · --radius-pill 999px
- Light: --success #0d9488→#0f766e (4.86:1 on soft) · --danger #e11d48→#be123c (5.24) · --warning #0891b2→#0e7490 (4.79)
         --text-faint #8b85a3→#6f6989 (≥4.62 on every surface)
- Dark:  --text-faint #7d6ea2→#9586bb (≥4.57 on every surface)
- Global status pill classes (.status-*) in style.css, replacing the duplicate copies in Sidebar.vue and
  SessionDetailView.vue; .status-cancelled = surface-3 / text-muted (5.48 light, 6.45 dark)

────────────────────────────────────────────

IMPLEMENTATION NOTES FOR BUILD AGENT

Phase 1
- SessionDetailView.vue: move the <CollapsibleSection title="Synthesis"> block (currently after the rounds, about l.340)
  to directly after <ResultBanner> (about l.192); default open.
- SessionDetailView.vue: First Opinions / Round N / Member trajectory / Cost & tokens start collapsed when
  status !== 'running' (use CollapsibleSection's existing default-open mechanism; no new state store).
- ResultBanner.vue: consensus case gets the agreed position as the headline text (data already in props); the
  final-positions list goes inside a <details> that is closed by default.
- style.css: add global .status-pill + .status-* (values above); delete the copies at Sidebar.vue:225-228 and
  SessionDetailView.vue:589-592.
- HomeView.vue: at max-width 600px, render the member table rows as grid blocks (model spans full width; role,
  temperature and remove on the second line); the table header is hidden at that width.
- Round.vue:20 <h4>, MemberTrajectory.vue:153 <h3>, CostFooter.vue:12 <h3>, Synthesis.vue:13 <h3>: remove (the
  CollapsibleSection already titles them). First check each has no use outside a CollapsibleSection.
- MemberTrajectory.vue:116 truncate(): strip Markdown (`**`, `__`, `#`, backticks, list markers) before slicing.
- SessionDetailView.vue:152 h2: always render store.session.query; CSS `display:-webkit-box; -webkit-line-clamp:3;
  -webkit-box-orient:vertical; overflow:hidden`. Keep "Show full prompt" for queries longer than the clamp.
- Sidebar.vue "+ New council": the secondary button style (surface bg, border-strong); HomeView submit: padding
  .75rem 1.75rem, --fs-md.

Phase 2
- style.css :root: add the type and radius tokens; replace every font-size/border-radius literal in *.vue and style.css
  with the nearest token (0.66–0.78rem→xs, 0.8–0.92rem→sm, 0.95–1.05rem→base, 1.1–1.25rem→md, 1.35–1.5rem→lg,
  1.85–2rem→xl; 4–6px→sm, 8px→md, 10–14px→lg, 999px/50%→pill; 50% stays 50% on circles).
- style.css: update the 5 color values above.
- SettingsCouncil.vue: field rows `display:grid; grid-template-columns: 14rem 1fr; align-items:center; gap:.5rem 1rem`.
- ResultBanner.vue: inner reason columns and peer-argument items: border → none; one 1px --border divider between
  members.
- HomeView.vue: merge the three option fieldsets into one; v-if on the file-mode radios = files.length > 0.

Phase 3
- InfoButton.vue / Sidebar collapse / App.vue theme-toggle: min-width/min-height 32px (toggle 36px) via padding.
- App.vue @media (max-width:600px): .topbar h1 font-size var(--fs-md); Sidebar collapsed card padding-bottom 0.
- App.vue theme toggle: inline SVG sun/moon, stroke currentColor, stroke-width 2, 16px.
- CostFooter.vue / SettingsSpend.vue money formatter: 0 → "$0", else toFixed(4).
- style.css: button transition → `color, background-color, border-color, box-shadow .15s ease`; add
  `@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }`.

────────────────────────────────────────────

FLAGGED FOR BUILD AGENT (functional — outside design scope)

- "agree, but in minority" appears on a session where every member agreed: the position "a" and "a) all into broad index
  funds" are counted as different positions (majority grouping uses raw strings). This is backend logic (audit should-fix #13).
- Spend caps are edited under Settings → Council, but shown (read-only) under Settings → Spend. Moving the inputs
  changes which form saves them, so it's a functional change.
- No DESIGN_SYSTEM.md / progress.txt / LESSONS.md exist in this repo; style.css is the token source of truth.
```

## Implemented 2026-12-09 — all 3 phases

Deviations from the notes above:
- `--fs-sm` is 0.875rem, not 0.85rem (35 call sites were 0.9rem buttons/labels; 0.85 shrank them more than needed).
- Settings → Council uses stacked labels (control under its label), not a 14rem two-column grid: same single
  left edge, and it also works at 375px.
- Extra fixes found while building: CollapsibleSection header is now a real `<button aria-expanded>` (was a
  click-only `<header>`, not keyboard-reachable); collapsibles had the global `section` padding (98px collapsed
  bars → 53px); mobile `#app`/card/fieldset padding reduced so the member rows fit at 375px.

Measured after: stagnated session answer at y=584 (was 5,798), page 3,367px (was 9,945); consensus session
1,203px (was 6,968); 375px stagnated page 6,362px (was 28,562); light-theme pills 4.79–5.48:1 (were 3.29–3.91).
