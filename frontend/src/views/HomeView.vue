<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api, type ModelRow } from '../api'
import { useSessionsStore } from '../stores/sessions'
import InfoButton from '../components/InfoButton.vue'

interface MemberRow { model: string; role: string; temp: string | number }

const router = useRouter()
const sessionsStore = useSessionsStore()

const models = ref<ModelRow[]>([])
const loading = ref(true)
const error = ref<string | null>(null)
const submitError = ref<string | null>(null)
const submitting = ref(false)

const query = ref('')
const memberRows = ref<MemberRow[]>([])
const devilsAdvocate = ref(false)
const normalizeMode = ref('normalize')
const files = ref<File[]>([])

// Per-session overrides (Settings → Council values are the defaults).
// Empty string = use the global default. All optional.
const overrides = ref({
  max_rounds: '',
  stagnation_patience: '',
  stagnation_threshold: '',
  chair_model: '',
  vision_model: '',
})

// Models flagged supports_vision in Settings → Models. Used to populate the
// per-session vision-pre-pass dropdown — only vision-capable picks get
// listed since the backend would reject anything else with a 400 anyway.
const visionCapableModels = computed(
  () => models.value.filter(m => m.supports_vision),
)

// `<input type="number">` makes v-model store a Number (or '' when empty), so we
// can't call .trim() directly. Coerce to string first.
const ovStr = (v: unknown) => String(v ?? '').trim()

const overrideError = computed(() => {
  const mr = ovStr(overrides.value.max_rounds)
  const sp = ovStr(overrides.value.stagnation_patience)
  const st = ovStr(overrides.value.stagnation_threshold)
  if (mr && (isNaN(Number(mr)) || Number(mr) < 0)) return 'Max rounds must be a non-negative integer'
  if (sp && (isNaN(Number(sp)) || Number(sp) < 1)) return 'Stagnation patience must be ≥ 1'
  if (st && (isNaN(Number(st)) || Number(st) < 0.5 || Number(st) > 1.0)) {
    return 'Stagnation threshold must be between 0.5 and 1.0'
  }
  if (sp && mr) {
    if (Number(sp) >= Number(mr)) {
      return `Stagnation patience (${sp}) must be less than max rounds (${mr}) — otherwise stagnation never triggers`
    }
  }
  return null
})

onMounted(async () => {
  try {
    const data = await api.getModels()
    models.value = data.models
    // Pre-populate one row per default_in_council model (or first model if none).
    const defaults = data.models.filter(m => m.default_in_council)
    const seed = defaults.length > 0 ? defaults : data.models.slice(0, 1)
    memberRows.value = seed.map(m => ({ model: m.name, role: 'default', temp: '' }))
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    loading.value = false
  }
})

const memberCount = computed(() => memberRows.value.length)
const modelByName = computed(() => Object.fromEntries(models.value.map(m => [m.name, m])))
// A member whose provider has no API key fails every call, so block on it.
const keylessModels = computed(() => [
  ...new Set(memberRows.value.map(r => r.model).filter(n => modelByName.value[n]?.has_key === false)),
])
const canSubmit = computed(() =>
  !submitting.value
  && query.value.trim().length > 0
  && memberCount.value >= 1
  && keylessModels.value.length === 0
  && overrideError.value === null
)
// Shown under the disabled Convene button so it never looks broken.
const blockedReason = computed(() => {
  if (models.value.length === 0) return 'Enable at least one model in Settings → Models.'
  if (keylessModels.value.length) return 'Add the missing API key, or pick another model.'
  if (!query.value.trim()) return 'Type a question to convene the council.'
  if (overrideError.value) return 'Fix the advanced setting marked above.'
  return null
})

function addMember() {
  if (models.value.length === 0) return
  // Default new row to a model not already chosen if possible, else the first model
  const used = new Set(memberRows.value.map(r => r.model))
  const fresh = models.value.find(m => !used.has(m.name)) || models.value[0]
  memberRows.value.push({ model: fresh.name, role: 'default', temp: '' })
}

function removeMember(index: number) {
  memberRows.value.splice(index, 1)
}

function onFilesChange(e: Event) {
  files.value = Array.from((e.target as HTMLInputElement).files || [])
}

async function onSubmit() {
  if (!canSubmit.value) return
  submitting.value = true
  submitError.value = null
  try {
    const fd = new FormData()
    fd.append('query', query.value)
    // Parallel arrays — order matters; member[i], role[i], temp[i] align by index.
    for (const row of memberRows.value) {
      fd.append('member', row.model)
      fd.append('role', row.role || 'default')
      fd.append('temp', (row.temp ?? '').toString().trim())
    }
    fd.append('normalize_mode', normalizeMode.value)
    if (devilsAdvocate.value) fd.append('devils_advocate', '1')
    for (const f of files.value) fd.append('files', f)
    // Optional overrides (skip empty so the backend falls back to globals).
    const mr = ovStr(overrides.value.max_rounds)
    const sp = ovStr(overrides.value.stagnation_patience)
    const st = ovStr(overrides.value.stagnation_threshold)
    const cm = ovStr(overrides.value.chair_model)
    const vm = ovStr(overrides.value.vision_model)
    if (mr) fd.append('max_rounds_override', mr)
    if (sp) fd.append('stagnation_patience_override', sp)
    if (st) fd.append('stagnation_threshold_override', st)
    if (cm) fd.append('chair_model_override', cm)
    if (vm) fd.append('vision_model_override', vm)

    const res = await api.runCouncil(fd)
    sessionsStore.refresh()
    router.push(`/sessions/${res.session_id}`)
  } catch (e) {
    submitError.value = (e as Error).message
    submitting.value = false
  }
}
</script>

<template>
  <section class="new-council">
    <h2>New Council</h2>

    <div v-if="loading" class="empty">Loading models...</div>
    <div v-else-if="error" class="error-banner">{{ error }}</div>

    <form v-else @submit.prevent="onSubmit">
      <div v-if="models.length === 0" class="setup-banner" role="status">
        No models are enabled yet. Turn one on in
        <router-link to="/settings/models">Settings → Models</router-link>.
      </div>
      <label>
        Your question
        <InfoButton>
          The question you want the council to debate. Each LLM gives a first opinion in parallel,
          then the council debates over multiple rounds until they reach consensus or you stop.
        </InfoButton>
        <textarea
          v-model="query"
          rows="6"
          required
          placeholder="Ask the council..."
        />
      </label>

      <fieldset>
        <legend>
          Members
          <InfoButton>
            Add one row per council member. The same model can appear multiple times with
            different roles or temperatures — e.g. one skeptic-Claude + one advocate-Claude.
            <strong>Role</strong> shapes the LLM's stance.
            <strong>Temperature</strong>: 0 = deterministic, 1 = balanced (default), 2 = very creative.
          </InfoButton>
        </legend>

        <details class="roles-help">
          <summary>What do the roles mean?</summary>
          <p class="meta">
            Each non-default role appends a short instruction to that member's system prompt
            (shown in italics). It nudges the LLM toward a particular stance without changing the
            question or peer context. You can mix roles — e.g. one skeptic + one advocate + one
            domain expert often surfaces stronger arguments than four "defaults."
          </p>
          <dl class="roles-list">
            <dt><span class="role-pill role-default">default</span></dt>
            <dd>
              No extra instruction. The LLM follows the standard council system prompt only — give a
              first opinion, debate peers, vote agree / disagree, output the structured JSON block.
              <em class="when-to">Use when you want each model's "natural" answer.</em>
            </dd>

            <dt><span class="role-pill role-skeptic">skeptic</span></dt>
            <dd>
              <em>Appended to system prompt:</em>
              <blockquote>
                You are the council's skeptic. Probe assumptions, demand evidence,
                and raise plausible counter-examples before agreeing.
              </blockquote>
              Pushes the LLM toward critical evaluation. Slows premature consensus, surfaces hidden
              assumptions. Pairs well with an advocate or domain expert.
            </dd>

            <dt><span class="role-pill role-advocate">advocate</span></dt>
            <dd>
              <em>Appended to system prompt:</em>
              <blockquote>
                You are the council's advocate. Argue strongly for the position you judge most likely
                correct; defend it with concrete reasons.
              </blockquote>
              Pushes the LLM toward firm commitment with concrete justifications. Useful when the
              council tends toward hedging.
            </dd>

            <dt><span class="role-pill role-expert">domain expert</span></dt>
            <dd>
              <em>Appended to system prompt:</em>
              <blockquote>
                You are the council's domain expert. Bring specialized knowledge to bear and correct
                vague or imprecise claims with specifics.
              </blockquote>
              Pushes the LLM toward technical specificity. Best on a model you trust to know the
              domain (e.g. assign Claude Opus or GPT-5 the expert role on a security or medical
              question).
            </dd>
          </dl>

          <p class="meta">
            <strong>Devil's advocate</strong> (a separate checkbox below) is different from these
            roles: it picks ONE random member at runtime and appends a "steelman the opposition"
            paragraph regardless of the role you set. The DA's vote is excluded from the consensus
            check so they don't single-handedly block agreement.
          </p>
        </details>

        <div class="members-table-wrap">
          <table class="members-table">
            <thead>
              <tr>
                <th class="col-num">#</th>
                <th>Model</th>
                <th>Role</th>
                <th>Temperature</th>
                <th class="col-action"></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, idx) in memberRows" :key="idx">
                <td class="col-num">m{{ idx + 1 }}</td>
                <td>
                  <select v-model="row.model" :aria-label="`Model for member m${idx + 1}`">
                    <option v-for="m in models" :key="m.name" :value="m.name">
                      {{ m.name }}
                    </option>
                  </select>
                  <span v-if="modelByName[row.model]?.has_key === false" class="no-key">No API key</span>
                </td>
                <td data-label="Role">
                  <select v-model="row.role" :aria-label="`Role for member m${idx + 1}`">
                    <option value="default">default</option>
                    <option value="skeptic">skeptic</option>
                    <option value="advocate">advocate</option>
                    <option value="domain-expert">domain expert</option>
                  </select>
                </td>
                <td data-label="Temperature">
                  <input
                    type="number"
                    v-model="row.temp"
                    :aria-label="`Temperature for member m${idx + 1}`"
                    step="0.1"
                    min="0"
                    max="2"
                    placeholder="1.0"
                  />
                </td>
                <td class="col-action">
                  <button
                    type="button"
                    class="row-remove"
                    :disabled="memberRows.length <= 1"
                    @click="removeMember(idx)"
                    :aria-label="`Remove member m${idx + 1}`"
                  >×</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="keylessModels.length" class="setup-banner" role="status">
          No API key for <strong>{{ keylessModels.join(', ') }}</strong>. Add it in
          <router-link to="/settings/keys">Settings → API keys</router-link>, or pick another model.
        </div>

        <div class="add-member-row">
          <button type="button" class="add-member-btn" @click="addMember">+ Add member</button>
          <span class="form-meter">
            <strong>{{ memberCount }}</strong> member{{ memberCount === 1 ? '' : 's' }}
          </span>
        </div>
      </fieldset>

      <fieldset class="options">
        <legend>Options</legend>
        <label>
          <input type="checkbox" v-model="devilsAdvocate" />
          Devil's advocate
          <InfoButton>
            One random member gets a steelman-the-opposition system prompt and is excluded from the
            consensus check. Helps prevent groupthink.
          </InfoButton>
        </label>

        <div class="option-block">
          <span class="option-label">
            Files
            <InfoButton>
              Optional. PDFs, images (jpg/png), and text/markdown files are supported.
              Up to 100 MB per file, 400 MB total.
            </InfoButton>
          </span>
          <input
            type="file"
            multiple
            aria-label="Attach files"
            accept=".pdf,.png,.jpg,.jpeg,.txt,.md,.docx,.html,.htm"
            @change="onFilesChange"
          />
          <p v-if="files.length > 0" class="form-meter">
            <strong>{{ files.length }}</strong> file{{ files.length === 1 ? '' : 's' }} attached
          </p>
        </div>

        <!-- File mode only changes how attachments are sent, so it appears
             once there is an attachment. -->
        <div v-if="files.length > 0" class="option-block" role="radiogroup" aria-label="File mode">
          <span class="option-label">
            File mode
            <InfoButton>
              <strong>Normalize:</strong> PDFs are extracted to text + page images locally; every LLM sees
              the exact same input.<br /><br />
              <strong>Native passthrough:</strong> each LLM receives the original PDF if its API supports
              it (Claude, Gemini); OpenAI/Grok skip native PDFs.
            </InfoButton>
          </span>
          <label>
            <input type="radio" v-model="normalizeMode" value="normalize" />
            Normalize (fair comparison)
          </label>
          <label>
            <input type="radio" v-model="normalizeMode" value="native" />
            Native passthrough
          </label>
        </div>
      </fieldset>

      <details class="advanced-overrides">
        <summary>Advanced settings (override defaults for this council)</summary>
        <p class="meta">
          Leave any field blank to use the global default from
          Settings → Council. These overrides apply only to this council;
          re-runs of this session inherit them automatically.
        </p>

        <div class="overrides-grid">
          <label>
            Max rounds
            <InfoButton>
              Hard upper bound on debate rounds. The council may stop earlier on consensus or stagnation.
            </InfoButton>
            <input
              type="number"
              v-model="overrides.max_rounds"
              min="0"
              max="50"
              placeholder="(use default)"
            />
          </label>

          <label>
            Stagnation patience (rounds)
            <InfoButton>
              How many CONSECUTIVE rounds of near-identical positions before the debate stops as "stagnated".
              Default is 1 — stop on the first stagnant round. Higher values give the debate more chances
              to break out. Must be less than Max rounds.
            </InfoButton>
            <input
              type="number"
              v-model="overrides.stagnation_patience"
              min="1"
              max="20"
              placeholder="(default 1)"
            />
          </label>

          <label>
            Stagnation similarity threshold (0.5–1.0)
            <InfoButton>
              Position similarity required to count a round as stagnant. 0.92 ≈ 92% text similarity.
              Lower = looser (debates stagnate faster); higher = stricter.
            </InfoButton>
            <input
              type="number"
              v-model="overrides.stagnation_threshold"
              min="0.5"
              max="1.0"
              step="0.01"
              placeholder="(use default)"
            />
          </label>

          <label>
            Chair model
            <InfoButton>
              The LLM that synthesizes the final answer if the council doesn't reach consensus.
              Defaults to the chair set in Settings → Council.
            </InfoButton>
            <select v-model="overrides.chair_model">
              <option value="">(use default)</option>
              <option v-for="m in models" :key="m.name" :value="m.name">{{ m.name }}</option>
            </select>
          </label>

          <label>
            Vision pre-pass model
            <InfoButton>
              Describes uploaded images before round 0 so text-only members can debate
              visual content. Only models marked <strong>Vision</strong> in Settings → Models appear
              here. Leave blank to use the global setting (or auto-select from the council).
            </InfoButton>
            <select v-model="overrides.vision_model">
              <option value="">(use default)</option>
              <option v-for="m in visionCapableModels" :key="m.name" :value="m.name">{{ m.name }}</option>
            </select>
            <p v-if="visionCapableModels.length === 0" class="meta hint">
              No vision-capable models yet — enable one in Settings → Models.
            </p>
          </label>
        </div>

        <p v-if="overrideError" class="override-error">⚠ {{ overrideError }}</p>
      </details>

      <button
        type="submit"
        class="convene"
        :disabled="!canSubmit"
        :aria-describedby="!submitting && blockedReason ? 'convene-hint' : undefined"
      >
        <span v-if="submitting">Convening…</span>
        <span v-else>Convene the council</span>
      </button>
      <p v-if="!submitting && blockedReason" id="convene-hint" class="convene-hint">{{ blockedReason }}</p>
      <div v-if="submitError" class="error-banner" role="alert">{{ submitError }}</div>
    </form>
  </section>
</template>

<style scoped>
.setup-banner {
  padding: 0.75rem 1rem;
  background: var(--warning-soft);
  color: var(--text);
  border: 1px solid var(--warning);
  border-radius: var(--radius);
  margin: 1rem 0;
}
.no-key {
  display: block;
  margin-top: 0.25rem;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--danger);
}
.convene-hint {
  margin: 0.5rem 0 0;
  font-size: var(--fs-sm);
  color: var(--text-muted);
}
.error-banner {
  padding: 0.75rem 1rem;
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid var(--danger);
  border-radius: var(--radius);
  margin: 1rem 0;
}

/* fieldset defaults to min-width: min-content, which would grow it to the
   table's width instead of letting the wrapper scroll. */
fieldset { min-width: 0; }
.members-table-wrap { overflow-x: auto; }

.members-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
}

.members-table th {
  text-align: left;
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-weight: 600;
}

.members-table td {
  padding: 0.55rem 0.75rem;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}

.members-table tr:last-child td { border-bottom: none; }

.col-num {
  width: 3rem;
  font-family: "SF Mono", Monaco, monospace;
  font-size: var(--fs-sm);
  color: var(--text-muted);
  font-weight: 500;
}

.col-action { width: 3rem; text-align: right; }

.row-remove {
  width: 2.25rem;
  height: 2.25rem;
  padding: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  border: 1px solid transparent;
  color: var(--text-faint);
  font-size: var(--fs-md);
  line-height: 1;
  cursor: pointer;
}

.row-remove:hover:not(:disabled) {
  background: var(--danger-soft);
  border-color: var(--danger);
  color: var(--danger);
}

.row-remove:disabled { cursor: not-allowed; opacity: 0.4; }

.members-table input[type="number"] { width: 5rem; padding: 0.35rem 0.5rem; }
.members-table select { width: 100%; padding: 0.35rem 2rem 0.35rem 0.6rem; min-width: 130px; }

.add-member-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  margin-top: 0.75rem;
  padding-top: 0.5rem;
}

.add-member-btn {
  padding: 0.45rem 0.95rem;
  background: var(--surface-2);
  color: var(--primary);
  border: 1px dashed var(--primary);
  border-radius: var(--radius);
  font-size: var(--fs-sm);
  font-weight: 500;
}

.add-member-btn:hover {
  background: var(--primary-soft);
  border-style: solid;
}

.form-meter { font-size: var(--fs-sm); color: var(--text-muted); }
.form-meter strong { color: var(--text); }

/* ---- Roles help expandable ---- */
.roles-help {
  margin: 0.5rem 0 1rem;
  padding: 0.6rem 0.85rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.roles-help summary {
  min-height: 2rem;
  cursor: pointer;
  font-weight: 600;
  font-size: var(--fs-sm);
  color: var(--primary);
  list-style: none;
  display: flex;
  align-items: center;
  gap: 0.4rem;
}

.roles-help summary::before {
  content: '▸';
  display: inline-block;
  font-size: var(--fs-xs);
  transition: transform 0.15s ease;
}

.roles-help[open] summary::before { transform: rotate(90deg); }
.roles-help summary::-webkit-details-marker { display: none; }

.roles-help > p.meta { margin: 0.75rem 0; }

.roles-list {
  margin: 0.75rem 0 0;
  display: grid;
  gap: 0.85rem;
}

.roles-list dt { margin: 0; display: flex; align-items: center; }

.roles-list dd {
  margin: 0.3rem 0 0;
  padding: 0;
  font-size: var(--fs-sm);
  line-height: 1.55;
}

.roles-list dd em {
  display: block;
  font-style: normal;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-bottom: 0.3rem;
  font-weight: 600;
}

.roles-list dd em.when-to {
  display: inline;
  font-style: italic;
  text-transform: none;
  letter-spacing: 0;
  color: var(--text-muted);
  font-weight: 400;
  margin: 0;
}

.roles-list dd blockquote {
  margin: 0 0 0.5rem 0;
  padding: 0.55rem 0.85rem;
  background: var(--surface-2);
  border-left: 3px solid var(--primary);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  font-style: italic;
  color: var(--text);
  font-size: var(--fs-sm);
}

.role-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.18rem 0.6rem;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.01em;
}

.role-default { background: var(--surface-3); color: var(--text-muted); }
.role-skeptic { background: var(--warning-soft); color: var(--warning); }
.role-advocate { background: var(--primary-soft); color: var(--primary); }
.role-expert { background: var(--success-soft); color: var(--success); }

.advanced-overrides {
  margin: 1.25rem 0 0;
  padding: 0.9rem 1.1rem;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}
.advanced-overrides summary {
  cursor: pointer;
  font-weight: 600;
  font-size: var(--fs-sm);
  color: var(--primary);
  user-select: none;
}
.advanced-overrides .meta {
  margin: 0.55rem 0 0.85rem;
  color: var(--text-muted);
  font-size: var(--fs-sm);
  line-height: 1.5;
}
.overrides-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.85rem 1.1rem;
}
@media (max-width: 720px) {
  .overrides-grid { grid-template-columns: 1fr; }
}
.overrides-grid label {
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
  font-size: var(--fs-sm);
}
.overrides-grid input,
.overrides-grid select {
  font-family: inherit;
  font-size: var(--fs-sm);
  padding: 0.4rem 0.55rem;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  color: var(--text);
}
.overrides-grid input::placeholder { color: var(--text-faint); }
.overrides-grid .meta.hint {
  margin: 0.25rem 0 0;
  font-size: var(--fs-xs);
  color: var(--text-muted);
  font-style: italic;
}
.override-error {
  margin: 0.85rem 0 0;
  padding: 0.55rem 0.75rem;
  background: var(--warning-soft);
  border-left: 3px solid var(--warning);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  font-size: var(--fs-sm);
  color: var(--text);
}

.new-council > h2 { margin-top: 0; }

/* One "Options" group instead of three single-purpose fieldsets. */
.options { display: flex; flex-direction: column; gap: 0.85rem; }
.options label { margin: 0; }
.option-block { display: flex; flex-direction: column; gap: 0.4rem; }
.option-label {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  font-weight: 500;
  font-size: var(--fs-sm);
}
.option-block .form-meter { margin: 0; }

/* The one primary action on this screen. */
.convene {
  margin-top: 1.25rem;
  padding: 0.75rem 1.75rem;
  font-size: var(--fs-md);
}

@media (max-width: 600px) {
  /* Each member becomes a two-line block: model across the full width, then
     role / temperature / remove. No sideways scrolling inside the form. */
  .members-table-wrap { overflow-x: visible; }
  .members-table thead { display: none; }
  .members-table, .members-table tbody { display: block; width: 100%; }
  .members-table tr {
    display: grid;
    grid-template-columns: 2rem minmax(0, 1fr) 6rem 2.5rem;
    grid-template-areas:
      "num  model model model"
      "role role  temp  action";
    gap: 0.5rem;
    align-items: center;
    padding: 0.65rem 0;
    border-bottom: 1px solid var(--border);
  }
  .members-table tr:last-child { border-bottom: none; }
  .members-table td { display: block; padding: 0; border: 0; }
  .members-table td:nth-child(1) { grid-area: num; }
  .members-table td:nth-child(2) { grid-area: model; }
  .members-table td:nth-child(3) { grid-area: role; }
  .members-table td:nth-child(4) { grid-area: temp; }
  .members-table td:nth-child(5) { grid-area: action; align-self: end; }
  /* The column headers are hidden here, so label the second-line fields. */
  .members-table td[data-label]::before {
    content: attr(data-label);
    display: block;
    margin-bottom: 0.2rem;
    font-size: var(--fs-xs);
    color: var(--text-muted);
  }
  .members-table select { min-width: 0; min-height: 2.25rem; }
  .members-table input[type="number"] { width: 100%; min-height: 2.25rem; }
  .new-council { padding: 1rem; }
  .new-council fieldset { padding: 0.75rem; }
  .convene { width: 100%; }
}
</style>
