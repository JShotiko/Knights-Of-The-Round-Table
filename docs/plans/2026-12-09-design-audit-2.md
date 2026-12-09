# Design audit, second pass — 2026-12-09

Tools: the design-audit skill and a live walk of Home, all four session states and the six Settings tabs at 1440px
and 375px, in both themes, with measured contrast, layout and dates. The first pass
(`2026-12-09-design-audit.md`) is implemented; this covers what it left and what was added since.
Scope: visual only. Two functional findings are listed at the end.

```
DESIGN AUDIT RESULTS

Overall Assessment: the first pass held: answer-first layout, a type and radius scale, readable status pills. What is
left is a consensus answer with no reasons, labels that say the opposite of what they mean, times shown in UTC, and
boxes nested three to four levels deep.

────────────────────────────────────────────

PHASE 1 — Critical

- Consensus answer: the banner shows only the position ("Rust"); the reasons are inside collapsed rounds (9 of 16
  sessions end this way) → up to 3 reasons from the agreeing members' final contributions under the answer → an
  answer needs its "why" on the first screen.
- Failed session: the raw provider error, repeated per member, sits in the muted meta line; the banner only says
  "Every member errored" → error details inside the banner, deduplicated, with a link to Settings → API keys →
  error state is technical and placed where nobody reads.
- Labels toggle: "Show debate labels (A/B/C)" is styled active (near-white, the brightest control on the page) while
  labels are hidden, with no aria-pressed → plain toolbar button that looks pressed only when A/B/C labels show →
  state and label contradict each other.
- Contribution "Dissent:" in red on members who voted agree (the field holds their reasoning) → "Reasoning" in
  neutral styling for agree; red "Dissent" only for disagree → a red alarm on an agreeing member misleads.
- Timestamps: UTC shown as local (a 14:47 Tbilisi session reads 10:47), two formats (sidebar date, header
  date+seconds), same-day reruns indistinguishable in the sidebar → local time everywhere: header
  "25 May 2026, 14:47", sidebar "25 May · 14:47" → wrong times, unfindable reruns.
- "changed" badge in dark theme: white on cyan-400, 1.81:1 → dark text (--on-warning) → unreadable.
- Phone: role and temperature inputs under each member are unlabeled; on a session the answer starts at 732px of an
  812px screen behind two full-width disclosure bars (full prompt, member roles) → "Role" / "Temp" labels at
  ≤600px; one "Prompt & roles" disclosure placed after the answer → the core form and the answer.

Review: each one hides the answer, states something false, or fails accessibility.

────────────────────────────────────────────

PHASE 2 — Refinement

- Nested boxes: Home card → Members fieldset → roles box; Round section → round body → majority / position /
  reasoning boxes with colored left bars; chair's answer card → inner bordered box → one surface per section;
  groups inside separated by spacing and hairlines → noise.
- Four disclosure styles (native ▸, banner "•" rows, section chevrons, roles box) → one chevron style.
- Trajectory with 3+ rounds: 1,146px of grid in 877px; the latest round starts off-screen with no cue → scroll the
  grid to the latest round when it opens, fade the right edge while more content exists → final positions hidden.
- Repetition: each contribution repeats the active tab's model as a pill; the cost table has an m1/m2 column next to
  the model; "How each member voted" shows on sessions where nobody voted → remove / hide when total_rounds is 0.
- Controls: dashed "+ Add member" looks like the dashed file zone; native "Choose files"; UA-gray placeholders and a
  "1.0" temperature placeholder that reads as a value; Settings → Models "Delete" beside "Disable" at equal weight
  → secondary buttons; --text-faint placeholders, "auto"; Delete as a ghost button at the row end.
- Numbers and labels: token counts unformatted (11196) and left-aligned; API key rows labeled by env var
  (ANTHROPIC_API_KEY); "Your question" vs uppercase "MEMBERS"/"OPTIONS" legends → right-aligned tabular numbers
  with separators; provider names with the env var muted; one label style.

Review: none of these block use, but they read as assembled rather than designed.

────────────────────────────────────────────

PHASE 3 — Polish

- Focus: only inputs and collapsible toggles use --focus-ring; buttons and links fall back to the UA blue ring →
  one :focus-visible rule.
- Member tabs have no tab semantics → role=tablist/tab, aria-selected, arrow-key switching.
- Sidebar: the hidden macOS scrollbar leaves the last row cut with no cue; the phone history toggle is a bare "›" →
  bottom fade when more rows exist; a "History" label on phones.
- First-opinion excerpts read "Reasoning: Reasoning:" when the model's text already starts with the label → add the
  label only when missing.
- Spend tab: manual Refresh button → refresh on open, remove the button.

Review: small, but they make the app keyboard- and screen-reader-complete and remove the last rough edges.

────────────────────────────────────────────

DESIGN_SYSTEM UPDATES REQUIRED (style.css is the token source; there is no DESIGN_SYSTEM.md)

- --on-warning: light #ffffff, dark var(--bg) (text on a filled --warning surface; dark 1.81:1 → about 11:1).
- One global :focus-visible rule using the existing --focus-ring.
- format.ts: formatDateTime / formatShortDateTime (local time, Intl.DateTimeFormat) and formatCount (separators).

────────────────────────────────────────────

IMPLEMENTATION NOTES FOR BUILD AGENT

Phase 1
- ResultBanner.vue: `consensusReasons` = up to 3 distinct pros (toPlainText) from the last round's contributions with
  vote=agree; render `<ul class="answer-reasons">` under `.answer`, --fs-sm, --text-muted.
- SessionDetailView.vue meta line: render stop_reason only when status is not failed. ResultBanner.vue failed branch:
  `<details class="more">` "Error details" listing stop_reason split on '; ' and deduplicated, plus
  `<router-link to="/settings/keys">Check API keys</router-link>`.
- SessionDetailView.vue labels toggle: `.toolbar-btn` with `aria-pressed="!showRealNames"`, text "A/B/C labels";
  `[aria-pressed=true]` = --primary-soft background, --primary text and border.
- Contribution.vue dissent block: label `vote === 'agree' ? 'Reasoning' : 'Dissent'`; agree uses --border-strong
  left bar and --text label; disagree keeps --danger.
- format.ts formatDateTime / formatShortDateTime; SessionDetailView.vue:181 and Sidebar.vue:68 use them.
- style.css --on-warning; MemberTrajectory.vue `.changed-tag`, `.legend-changed` color: var(--on-warning).
- HomeView.vue ≤600px: `data-label` on role/temp cells, `td[data-label]::before` label in --fs-xs --text-muted.
- SessionDetailView.vue: merge "Show full prompt" + "Member roles" into one `<details>` "Prompt & roles" after Synthesis.

Phase 2
- Fieldsets, the roles box, round body, position/reasoning boxes and the synthesis inner box lose their background and
  border; groups separated by --border hairlines and 1rem gaps.
- ResultBanner `.more` and SessionDetailView details summaries use the CollapsibleSection chevron (rotating ›).
- MemberTrajectory.vue: on open scroll `.trajectory-grid` to scrollWidth; `.has-more` right-edge mask while
  scrollLeft + clientWidth < scrollWidth.
- Contribution.vue: drop the model pill; CostFooter.vue: drop the member-id column; ResultBanner: hide "How each
  member voted" when total_rounds is 0.
- HomeView.vue: "+ Add member" solid secondary; file input visually hidden behind a secondary "Choose files" label
  plus a file list; style.css `::placeholder { color: var(--text-faint) }`; temperature placeholder "auto".
- SettingsModels.vue: Delete moves to the row end, ghost danger, 1rem gap from Disable.
- CostFooter.vue: numeric columns right-aligned, tabular-nums, formatCount. SettingsKeys.vue: provider name primary,
  env var as muted code. HomeView.vue "Your question" label uses the legend style.

Phase 3
- style.css: `:where(button, a, summary, [role=tab]):focus-visible { outline: none; box-shadow: var(--focus-ring) }`.
- Round.vue, SessionDetailView.vue first-opinion tabs, InFlightRound.vue: role=tablist/tab/tabpanel, aria-selected,
  ←/→ moves selection.
- Sidebar.vue: bottom fade mask while the list can scroll further; collapsed toggle shows "History" at ≤600px.
- firstOpinionProse.ts: prefix "Reasoning: " only when the text does not already start with "Reasoning".
- SettingsSpend.vue: load on mount (already) and remove the Refresh button.

────────────────────────────────────────────

FLAGGED FOR BUILD AGENT (not design)

- Settings → Pricing has gemini-2.5-flash at 0 / 0, so every Gemini call costs $0 and spend caps never trigger.
  Enter the provider's current price.
- Spend caps are still edited under Settings → Council and only shown under Spend (open since the first pass).
```

## Implemented 2026-12-09 — all 3 phases

Deviations from the notes above:
- Consensus reasons come from the structured `pros` field, so sessions recorded before that field existed show
  the answer without reasons (for example the 2026-05-25 Rust session).
- The file input keeps its existing styled control; only "+ Add member" changed (dashed → standard button).
- A contribution's long-form reasoning keeps its subtle panel: it is the one remaining inner surface, kept on
  purpose for multi-paragraph text.
- The collapsed sidebar shows "History ›" at every width, not only on phones.

Measured after: phone session answer card at 633px (was 732) with its first line on the first screen; "changed"
badge in dark theme 11.08:1 (was 1.81); trajectory with 3 rounds opens scrolled to the latest round; failed
session shows one deduplicated error (was the same message twice in the meta line).
