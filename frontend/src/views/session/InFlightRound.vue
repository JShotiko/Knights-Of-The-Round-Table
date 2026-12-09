<script setup>
import { ref, computed } from 'vue'
import { onTablistKeydown } from '../../tabs'

const props = defineProps({
  roundIndex: { type: Number, required: true },
  // {member_id: model_name} — used to label tabs while we don't have the
  // round's anonymized label_map yet (that arrives with round_finished).
  memberIdToModel: { type: Object, required: true },
  finishedMembers: { type: Set, required: true },
  memberErrors: { type: Object, required: true },
  // {`${member_id}::${round}`: streamed text}
  liveBuffers: { type: Object, required: true },
})

const memberIds = computed(() => Object.keys(props.memberIdToModel))
const activeMember = ref(memberIds.value[0] || null)

function liveBufferFor(mid) {
  return props.liveBuffers[`${mid}::${props.roundIndex}`] || ''
}

function statusFor(mid) {
  if (props.memberErrors[mid]) return 'error'
  if (props.finishedMembers.has(mid)) return 'done'
  if (liveBufferFor(mid)) return 'streaming'
  return 'pending'
}

const progressLabel = computed(() => {
  const total = memberIds.value.length
  const done = memberIds.value.filter(m => props.finishedMembers.has(m) || props.memberErrors[m]).length
  return `${done}/${total} members complete`
})
</script>

<template>
  <section class="in-flight-round">
    <div class="header">
      <h4>
        {{ roundIndex === 0 ? 'First opinions' : `Round ${roundIndex}` }}
        <span class="badge live">live</span>
      </h4>
      <span class="progress">{{ progressLabel }}</span>
    </div>

    <div
      class="tabs"
      role="tablist"
      aria-label="Members answering now"
      @keydown="onTablistKeydown($event, memberIds, activeMember, id => activeMember = id)"
    >
      <button
        v-for="mid in memberIds"
        :key="mid"
        type="button"
        class="tab"
        role="tab"
        :aria-selected="mid === activeMember"
        :tabindex="mid === activeMember ? 0 : -1"
        :class="{ active: mid === activeMember, [`status-${statusFor(mid)}`]: true }"
        @click="activeMember = mid"
      >
        <span class="status-dot" :class="`status-${statusFor(mid)}`" />
        <code>{{ memberIdToModel[mid] }}</code>
        <span v-if="statusFor(mid) === 'streaming'" class="hint">…</span>
        <span v-else-if="statusFor(mid) === 'done'" class="hint">✓</span>
        <span v-else-if="statusFor(mid) === 'error'" class="hint">✗</span>
      </button>
    </div>

    <div class="panel" role="tabpanel">
      <p v-if="memberErrors[activeMember]" class="member-error">
        Provider error: <code>{{ memberErrors[activeMember] }}</code>
      </p>
      <pre v-else-if="liveBufferFor(activeMember)">{{ liveBufferFor(activeMember) }}</pre>
      <p v-else class="meta">
        Waiting for answer from <code>{{ memberIdToModel[activeMember] }}</code>…
      </p>
    </div>
  </section>
</template>

<style scoped>
.in-flight-round {
  background: var(--surface);
  border: 1px solid var(--primary-soft);
  border-radius: var(--radius-lg);
  padding: 1.25rem 1.5rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
  position: relative;
}

.in-flight-round::before {
  content: '';
  position: absolute;
  top: 0; left: 0; right: 0;
  height: 2px;
  background: linear-gradient(90deg, var(--primary), var(--accent), var(--primary));
  background-size: 200% 100%;
  animation: scroll-gradient 2s linear infinite;
  border-radius: var(--radius-lg) var(--radius-lg) 0 0;
}

@keyframes scroll-gradient {
  0% { background-position: 0% 0; }
  100% { background-position: 200% 0; }
}

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 0 0 0.75rem;
}

.header h4 {
  margin: 0;
  font-size: var(--fs-base);
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.badge.live {
  background: var(--primary-soft);
  color: var(--primary);
  font-size: var(--fs-xs);
  font-weight: 600;
  padding: 0.15rem 0.55rem;
  border-radius: var(--radius-pill);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.progress { font-size: var(--fs-sm); color: var(--text-muted); }

.tabs {
  display: flex;
  gap: 0;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}

.tab {
  padding: 0.5rem 0.9rem;
  border: none;
  background: transparent;
  color: var(--text-muted);
  font-size: var(--fs-sm);
  font-weight: 500;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.tab:hover { color: var(--text); }
.tab.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }
.tab code { background: transparent; padding: 0; font-size: var(--fs-sm); }
.tab .hint { font-size: var(--fs-xs); color: var(--text-faint); }

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--text-faint);
  flex-shrink: 0;
}
.status-dot.status-pending { background: var(--text-faint); }
.status-dot.status-streaming {
  background: var(--primary);
  animation: pulse 1s ease-in-out infinite;
}
.status-dot.status-done { background: var(--success); }
.status-dot.status-error { background: var(--danger); }

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.8); }
}

.panel {
  padding: 1rem 0.25rem 0.25rem;
  min-height: 160px;
}

.panel pre {
  background: var(--surface-2);
  white-space: pre-wrap;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: var(--fs-sm);
  line-height: 1.6;
  padding: 1rem 1.25rem;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  max-height: 400px;
  overflow-y: auto;
}

.panel pre::after {
  content: '▌';
  display: inline-block;
  margin-left: 0.2rem;
  color: var(--primary);
  animation: blink 1s steps(1) infinite;
}

@keyframes blink { 50% { opacity: 0; } }

.member-error {
  background: var(--danger-soft);
  color: var(--danger);
  padding: 0.6rem 0.85rem;
  border-radius: var(--radius);
  font-size: var(--fs-sm);
}
</style>
