<script setup lang="ts">
import { ref, shallowRef, onMounted, onBeforeUnmount, computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useSessionStore } from '../stores/session'
import { useSessionsStore } from '../stores/sessions'
import { useSessionStream } from '../composables/useSessionStream'
import { api } from '../api'
import { formatUsd, formatDateTime } from '../format'
import { onTablistKeydown } from '../tabs'
import Round from './session/Round.vue'
import InFlightRound from './session/InFlightRound.vue'
import Synthesis from './session/Synthesis.vue'
import CostFooter from './session/CostFooter.vue'
import ResultBanner from './session/ResultBanner.vue'
import MemberTrajectory from './session/MemberTrajectory.vue'
import CollapsibleSection from './session/CollapsibleSection.vue'
import ClarificationInput from './session/ClarificationInput.vue'
import FirstOpinionView from './session/FirstOpinionView.vue'
import VisionSummaryPanel from './session/VisionSummaryPanel.vue'

const props = defineProps({ id: { type: String, required: true } })
const router = useRouter()
const store = useSessionStore()
const sidebarStore = useSessionsStore()

// Default ON: show real model names on round tabs and contribution badges.
// The anonymized A/B/C labels are an LLM-debate-time property — meaningful
// to the models during the round (so they can't play favorites) but pure
// noise to the user viewing the post-debate transcript. The toggle lets the
// user flip back to A/B/C if they want to see what each model saw.
const showRealNames = ref(true)
const stopping = ref(false)
const rerunning = ref(false)
const activeRound0Member = ref<string | null>(null)

// Expand/Collapse all toggle for the collapsible sections below.
// null = sections keep their individual state; true/false force-syncs them.
const forceCollapse = ref<boolean | null>(null)
function expandAll()   { forceCollapse.value = true;  setTimeout(() => forceCollapse.value = null, 50) }
function collapseAll() { forceCollapse.value = false; setTimeout(() => forceCollapse.value = null, 50) }

// Which round will a clarification submitted RIGHT NOW apply to?
// If a round is currently streaming, the in-flight round is locked with its
// prompt — clarification queues for the NEXT round. Otherwise (between
// rounds, or before round 1 starts) it targets total_rounds + 1.
const nextRoundForClarification = computed(() => {
  if (store.inFlightRound !== null) return store.inFlightRound + 1
  return (store.session?.total_rounds || 0) + 1
})

const sse = shallowRef<ReturnType<typeof useSessionStream> | null>(null)
function attachSSE() {
  if (sse.value) return
  sse.value = useSessionStream(props.id, store, sidebarStore)
}
// useSSE gave up after its retry cap.
const streamLost = computed(() => sse.value?.status.value === 'error')

onMounted(async () => {
  await store.load(props.id)
  if (store.session?.status === 'running') {
    attachSSE()
  }
  // Pick a default tab so the round-0 panel isn't hidden during streaming.
  // Prefer the first persisted opinion (existing sessions); fall back to the
  // member_id_to_model order (fresh sessions where no opinion has streamed yet).
  if (store.firstOpinions.length > 0) {
    activeRound0Member.value = store.firstOpinions[0].member_id
  } else {
    const ids = Object.keys(store.memberIdToModel)
    if (ids.length > 0) activeRound0Member.value = ids[0]
  }
})

// If member_id_to_model populates AFTER mount (e.g. session.load completes
// late), pick a default tab the moment we have one — otherwise the user
// stares at hidden panels while tokens stream into liveBuffers.
//
// Watch a stable signature (string of keys) instead of `Object.keys(...)`
// directly: the latter returns a fresh array every dep-tracking pass and
// would re-fire the watcher on every getter re-run. `|` is safe as the
// separator because member ids are server-generated (`m1, m2, ...`).
watch(
  () => Object.keys(store.memberIdToModel).join('|'),
  () => {
    if (activeRound0Member.value !== null) return
    const ids = Object.keys(store.memberIdToModel)
    if (ids.length > 0) activeRound0Member.value = ids[0]
  },
)

onBeforeUnmount(() => {
  sse.value?.close()
  store.reset()
})

// If the route id changes (router reuse), reload. Vue Router reuses the
// component when only :id changes — onBeforeUnmount does NOT fire — so
// reset the store explicitly to drop session-A's transient state
// (synthesisError banner, liveBuffers, etc.) before loading session B.
watch(() => props.id, async (newId) => {
  sse.value?.close(); sse.value = null
  store.reset()
  await store.load(newId)
  if (store.session?.status === 'running') attachSSE()
  activeRound0Member.value = null
})

// Process sections start open only while the debate is live; once it's over
// the verdict and answer up top are what matter.
const isLive = computed(() => store.session?.status === 'running')
const hasFullPrompt = computed(() => (store.session?.query.length || 0) > 200)
const hasRoles = computed(() => Object.keys(store.session?.roles || {}).length > 0)
const promptRolesLabel = computed(() =>
  hasFullPrompt.value && hasRoles.value ? 'Full prompt & member roles'
    : hasFullPrompt.value ? 'Full prompt' : 'Member roles',
)

const exportUrl = computed(() => api.exportUrl(props.id))

async function stop() {
  stopping.value = true
  try {
    await api.stopCouncil(props.id)
  } finally {
    stopping.value = false
  }
}

async function rerun() {
  rerunning.value = true
  try {
    const res = await api.rerunSession(props.id)
    sidebarStore.refresh()
    router.push(`/sessions/${res.session_id}`)
  } catch (e) {
    rerunning.value = false
    alert(`Re-run failed: ${(e as Error).message}`)
  }
}

// First-opinion live content for streaming during round 0:
// Show the persisted content if available, otherwise the live buffer.
function round0Content(memberId) {
  const persisted = store.firstOpinions.find(o => o.member_id === memberId)
  if (persisted && persisted.content) return persisted.content
  return store.liveBuffers[`${memberId}::0`] || ''
}

const round0Members = computed(() => {
  return Object.entries(store.memberIdToDisplay).map(([mid, display]) => ({
    member_id: mid, model: display,
  }))
})
</script>

<template>
  <div v-if="store.loading && !store.session" class="empty">Loading session...</div>
  <div v-else-if="store.error && !store.session" class="error-banner">{{ store.error }}</div>

  <template v-else-if="store.session">
    <header class="session-header">
      <div class="title-row">
        <!-- The stored title is the query cut at 80 chars mid-word; show the
             real question and let CSS clamp it with a proper ellipsis. -->
        <h2 class="session-title">{{ store.session.query }}</h2>
        <div class="actions">
          <button
            v-if="store.session.status === 'running'"
            class="stop-btn"
            :disabled="stopping"
            @click="stop"
          >
            {{ stopping ? 'Stopping...' : 'Stop' }}
          </button>
          <a :href="exportUrl" class="export-btn">Export Markdown</a>
          <button class="rerun-btn" :disabled="rerunning" @click="rerun">
            {{ rerunning ? 'Re-running...' : 'Re-run' }}
          </button>
        </div>
      </div>
      <p class="meta">
        <span class="status-pill" :class="`status-${store.session.status}`">{{ store.session.status }}</span>
        <!-- A failed run's error belongs in the banner, not this meta line. -->
        <span v-if="store.session.stop_reason && !['running', 'failed'].includes(store.session.status)
                    && store.session.stop_reason !== store.session.status">
          · {{ store.session.stop_reason }}
        </span>
        · <time :datetime="store.session.created_at">{{ formatDateTime(store.session.created_at) }}</time>
      </p>
    </header>

    <ResultBanner
      :session="store.session"
      :rounds="store.rounds"
      :synthesis="store.synthesis"
      :member-id-to-model="store.memberIdToDisplay"
    />

    <!-- The chair's answer is what the user came for: directly under the
         verdict, never collapsible. The process sections below are evidence. -->
    <Synthesis
      :synthesis="store.synthesis"
      :live-stream="store.synthesisStream"
      :stop-reason="store.session.stop_reason"
    />

    <!-- Context, not the answer: one disclosure after it instead of two bars above. -->
    <details v-if="hasFullPrompt || hasRoles" class="prompt-roles disclosure">
      <summary>{{ promptRolesLabel }}</summary>
      <pre v-if="hasFullPrompt">{{ store.session.query }}</pre>
      <ul v-if="hasRoles">
        <li v-for="(role, mid) in store.session.roles" :key="mid">
          <code>{{ store.memberIdToModel[mid] || mid }}</code> →
          <span class="role-name">{{ role }}</span>
          <span v-if="store.session.temperatures && store.session.temperatures[mid] !== undefined"
                class="temp-tag">temp {{ store.session.temperatures[mid] }}</span>
        </li>
      </ul>
    </details>

    <div v-if="streamLost" class="error-banner" role="alert">
      Lost the live connection to this council. Refresh the page to see the latest state.
    </div>

    <div v-if="store.synthesisError" class="error-banner synthesis-error">
      <strong>Synthesis failed:</strong> {{ store.synthesisError }}
      <span class="meta">— the debate transcript is preserved; you can re-run to retry the chair.</span>
    </div>

    <section v-if="store.clarifications.length > 0" class="active-clarifications">
      <header>
        <strong>💬 Your clarifications in this debate</strong>
        <span class="meta">
          ({{ store.clarifications.length }}) — these are injected into every round prompt
          from <code>{{ store.clarifications[0]?.round_index }}</code> onward
        </span>
      </header>
      <ul>
        <li v-for="c in store.clarifications" :key="c.id">
          <span class="round-tag" :class="{ pending: c.round_index > (store.session.total_rounds || 0) }">
            {{ c.round_index > (store.session.total_rounds || 0)
                ? `queued for round ${c.round_index}`
                : `applied from round ${c.round_index}` }}
          </span>
          <span class="text">{{ c.text }}</span>
        </li>
      </ul>
    </section>

    <ClarificationInput
      v-if="store.session.status === 'running'"
      :session-id="store.session.id"
      :next-round="nextRoundForClarification"
    />

    <div class="section-toolbar">
      <button type="button" class="toolbar-btn" @click="expandAll">Expand all</button>
      <button type="button" class="toolbar-btn" @click="collapseAll">Collapse all</button>
      <button
        type="button"
        class="toolbar-btn"
        :aria-pressed="!showRealNames"
        title="Show the anonymous A/B/C labels the models saw during the debate"
        @click="showRealNames = !showRealNames"
      >A/B/C labels</button>
    </div>

    <CollapsibleSection
      v-if="store.sessionFiles.length > 0"
      title="Attached files"
      :badge="`${store.sessionFiles.length} file${store.sessionFiles.length === 1 ? '' : 's'}`"
      :force-open="forceCollapse"
      :default-open="isLive"
    >
      <ul class="files-list">
        <li v-for="f in store.sessionFiles" :key="f.filename">
          <code>{{ f.original_name }}</code>
          <span class="meta">({{ f.mime }}, {{ f.size_bytes }} bytes)</span>
        </li>
      </ul>
      <p class="meta">Mode: {{ store.session.normalize_mode }}</p>
    </CollapsibleSection>

    <!-- Vision pre-pass panel: shown live while images are being described,
         and as a persisted block afterward so the user can see what the
         council "saw" before the debate. Hidden when there are no images. -->
    <VisionSummaryPanel
      :running="store.visionRunning"
      :vision-model="store.visionModel"
      :image-sources="store.visionImageSources"
      :finished-sources="store.visionFinishedSources"
      :live-summaries="store.visionLiveSummaries"
      :summaries="store.visionSummaries"
    />

    <!-- Static First Opinions tabs render only once round 0 has produced
         persisted opinions. While round 0 is streaming the InFlightRound
         panel below takes over so the user can see which model is working
         right now and watch its tokens land. -->
    <CollapsibleSection
      v-if="store.firstOpinions.length > 0"
      title="First Opinions"
      :badge="`${round0Members.length} member${round0Members.length === 1 ? '' : 's'}`"
      :force-open="forceCollapse"
      :default-open="isLive"
    >
      <div
        class="tabs"
        role="tablist"
        aria-label="First opinions"
        @keydown="onTablistKeydown($event, round0Members.map(m => m.member_id), activeRound0Member, id => activeRound0Member = id)"
      >
        <button
          v-for="m in round0Members"
          :key="m.member_id"
          type="button"
          class="tab"
          role="tab"
          :aria-selected="m.member_id === activeRound0Member"
          :tabindex="m.member_id === activeRound0Member ? 0 : -1"
          :class="{ active: m.member_id === activeRound0Member }"
          @click="activeRound0Member = m.member_id"
        >
          <code>{{ m.model }}</code>
        </button>
      </div>
      <div v-for="m in round0Members" :key="m.member_id" class="tab-panel" role="tabpanel" v-show="m.member_id === activeRound0Member">
        <FirstOpinionView :content="round0Content(m.member_id)" />
      </div>
    </CollapsibleSection>

    <!-- In-flight round panel stays OUTSIDE collapsible — must always be
         visible during streaming. Covers round 0 (first opinions) when no
         persisted opinions exist yet, and any subsequent round whose index
         is past the last persisted round. -->
    <InFlightRound
      v-if="store.inFlightRound !== null
            && (
              (store.inFlightRound === 0 && store.firstOpinions.length === 0)
              || store.inFlightRound > (store.rounds[store.rounds.length - 1]?.index ?? 0)
            )"
      :round-index="store.inFlightRound"
      :member-id-to-model="store.memberIdToDisplay"
      :finished-members="store.finishedMembersThisRound"
      :member-errors="store.memberErrorsThisRound"
      :live-buffers="store.liveBuffers"
    />

    <CollapsibleSection
      v-for="round in store.rounds"
      :key="round.index"
      :title="`Round ${round.index}`"
      :badge="`${round.contributions.length} contribution${round.contributions.length === 1 ? '' : 's'}`"
      :force-open="forceCollapse"
      :default-open="isLive"
    >
      <div
        v-for="c in store.clarifications.filter(x => x.round_index === round.index)"
        :key="`clarif-${c.id}`"
        class="clarif-marker"
      >
        <strong>💬 You added before round {{ c.round_index }}:</strong>
        <span>{{ c.text }}</span>
      </div>
      <Round
        :round="round"
        :show-real-names="showRealNames"
        :member-id-to-model="store.memberIdToDisplay"
      />
    </CollapsibleSection>

    <CollapsibleSection
      v-if="store.rounds.length > 0 || store.firstOpinions.length > 0"
      title="Member trajectory"
      :force-open="forceCollapse"
      :default-open="isLive"
    >
      <MemberTrajectory
        :first-opinions="store.firstOpinions"
        :rounds="store.rounds"
        :member-id-to-model="store.memberIdToDisplay"
        :roles="store.session.roles || {}"
      />
    </CollapsibleSection>

    <CollapsibleSection
      title="Cost & tokens"
      :badge="formatUsd(store.session.total_cost_usd)"
      :force-open="forceCollapse"
      :default-open="isLive"
    >
      <CostFooter
        :per-member="store.perMember"
        :total-tokens-in="store.totalTokensIn"
        :total-tokens-out="store.totalTokensOut"
        :total-cost-usd="store.session.total_cost_usd"
      />
    </CollapsibleSection>
  </template>
</template>

<style scoped>
.empty { color: var(--text-faint); font-style: italic; padding: 2rem; text-align: center; }

.error-banner {
  padding: 0.75rem 1rem;
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid var(--danger);
  border-radius: var(--radius);
  margin: 1rem 0;
}

.session-header { margin-bottom: 1rem; }

.active-clarifications {
  background: var(--surface);
  border: 1px solid var(--primary-soft);
  border-radius: var(--radius-lg);
  padding: 0.85rem 1.1rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
}
.active-clarifications header {
  display: flex;
  align-items: baseline;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin-bottom: 0.55rem;
}
.active-clarifications header strong { color: var(--primary); font-size: var(--fs-base); }
.active-clarifications header .meta { color: var(--text-muted); font-size: var(--fs-sm); }
.active-clarifications header code {
  background: var(--surface-2);
  padding: 0.05rem 0.35rem;
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
}
.active-clarifications ul { list-style: none; padding: 0; margin: 0; }
.active-clarifications li {
  display: flex;
  align-items: flex-start;
  gap: 0.6rem;
  padding: 0.5rem 0.75rem;
  background: var(--surface-2);
  border-radius: var(--radius);
  margin-bottom: 0.4rem;
}
.active-clarifications .round-tag {
  background: var(--success-soft);
  color: var(--success);
  font-size: var(--fs-xs);
  font-weight: 600;
  padding: 0.15rem 0.55rem;
  border-radius: var(--radius-pill);
  flex-shrink: 0;
  text-transform: lowercase;
  letter-spacing: 0.03em;
}
.active-clarifications .round-tag.pending {
  background: var(--warning-soft);
  color: var(--warning);
}
.active-clarifications .text {
  font-size: var(--fs-sm);
  line-height: 1.45;
  color: var(--text);
}

.clarif-marker {
  background: var(--surface-2);
  border-left: 3px solid var(--primary);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  padding: 0.5rem 0.85rem;
  margin: 0 0 0.75rem;
  font-size: var(--fs-sm);
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.clarif-marker strong {
  color: var(--primary);
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.section-toolbar {
  display: flex;
  gap: 0.5rem;
  margin: 1rem 0 0.5rem;
  flex-wrap: wrap;
}
.toolbar-btn {
  font-size: var(--fs-sm);
  padding: 0.4rem 0.85rem;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  color: var(--text-muted);
  cursor: pointer;
}
.toolbar-btn:hover { color: var(--text); background: var(--surface-2); }
.toolbar-btn[aria-pressed="true"] {
  background: var(--primary-soft);
  color: var(--primary);
  border-color: var(--primary);
}

.files-list { list-style: none; padding: 0; margin: 0; }
.files-list li {
  padding: 0.5rem 0.75rem;
  background: var(--surface-2);
  border-radius: var(--radius);
  border: 1px solid var(--border);
  margin-bottom: 0.4rem;
  font-size: var(--fs-sm);
}

.prompt-roles {
  margin: 0 0 1.5rem;
  font-size: var(--fs-sm);
}
.prompt-roles pre {
  margin: 0.6rem 0 0;
  white-space: pre-wrap;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--text);
}
.prompt-roles ul { list-style: none; padding: 0; margin: 0.5rem 0 0; }
.prompt-roles li {
  padding: 0.3rem 0;
  font-size: var(--fs-sm);
  display: flex;
  align-items: center;
  gap: 0.4rem;
}
.prompt-roles code { background: transparent; padding: 0; font-weight: 600; }
.role-name { color: var(--primary); font-weight: 600; }
.temp-tag {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 0.05rem 0.55rem;
  font-size: var(--fs-xs);
  color: var(--text-muted);
  margin-left: auto;
}

.title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}

/* 18rem basis: on narrow screens the buttons wrap below instead of
   squeezing the title to one word per line. */
.title-row h2 { margin: 0; flex: 1 1 18rem; min-width: 0; }
.session-title {
  font-size: var(--fs-lg);
  line-height: 1.35;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.actions { display: flex; gap: 0.5rem; align-items: center; }

.stop-btn, .export-btn, .rerun-btn {
  font-size: var(--fs-sm);
  padding: 0.4rem 0.85rem;
  border-radius: var(--radius-sm);
  text-decoration: none;
  display: inline-flex;
  align-items: center;
  border: 1px solid;
  cursor: pointer;
  font-family: inherit;
  transition: color 0.15s ease, background-color 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}

.stop-btn { background: var(--danger-soft); color: var(--danger); border-color: var(--danger-soft); }
.stop-btn:hover:not(:disabled) { background: var(--danger); color: white; }

.export-btn { background: var(--surface); color: var(--text-muted); border-color: var(--border-strong); }
.export-btn:hover { background: var(--surface-2); color: var(--text); }

.rerun-btn { background: var(--primary-soft); color: var(--primary); border-color: var(--primary-soft); }
.rerun-btn:hover:not(:disabled) { background: var(--primary); color: var(--primary-on); }


.session-files {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 1.25rem 1.5rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
}

.session-files h3 { margin: 0 0 0.75rem; font-size: var(--fs-base); }
.session-files ul { list-style: none; padding: 0; margin: 0.5rem 0; }
.session-files li {
  padding: 0.5rem 0.75rem;
  background: var(--surface-2);
  border-radius: var(--radius);
  border: 1px solid var(--border);
  margin-bottom: 0.4rem;
  font-size: var(--fs-sm);
}

.round-zero {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 1.25rem 1.5rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
}

.tabs { display: flex; gap: 0; margin: 0.5rem 0 0; border-bottom: 1px solid var(--border); }

.tab {
  padding: 0.55rem 1.1rem;
  border: none;
  background: transparent;
  color: var(--text-muted);
  font-size: var(--fs-sm);
  font-weight: 500;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  transition: color 0.15s ease, border-color 0.15s ease;
  font-family: inherit;
}

.tab:hover { color: var(--text); }
.tab.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }
.tab code { background: transparent; padding: 0; }

.tab-panel {
  padding: 1.25rem 0.25rem 0.5rem;
  min-height: 200px;
}

.tab-panel pre {
  background: var(--surface-2);
  white-space: pre-wrap;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: var(--fs-base);
  line-height: 1.65;
  padding: 1rem 1.25rem;
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.debate-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 0 0 0.5rem;
}

.debate-header h3 { margin: 0; }

</style>
