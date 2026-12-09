<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import { useSessionsStore } from '../stores/sessions'
import InfoButton from '../components/InfoButton.vue'

const router = useRouter()
const sessionsStore = useSessionsStore()

const models = ref([])
const loading = ref(true)
const error = ref(null)
const submitError = ref(null)
const submitting = ref(false)

const query = ref('')
const memberRows = ref([])      // [{ model, role, temp }, ...]
const devilsAdvocate = ref(false)
const normalizeMode = ref('normalize')
const files = ref([])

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
const ovStr = (v) => String(v ?? '').trim()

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
    error.value = e.message
  } finally {
    loading.value = false
  }
})

const memberCount = computed(() => memberRows.value.length)
const canSubmit = computed(() =>
  !submitting.value
  && query.value.trim().length > 0
  && memberCount.value >= 1
  && overrideError.value === null
)

function addMember() {
  if (models.value.length === 0) return
  // Default new row to a model not already chosen if possible, else the first model
  const used = new Set(memberRows.value.map(r => r.model))
  const fresh = models.value.find(m => !used.has(m.name)) || models.value[0]
  memberRows.value.push({ model: fresh.name, role: 'default', temp: '' })
}

function removeMember(index) {
  memberRows.value.splice(index, 1)
}

function onFilesChange(e) {
  files.value = Array.from(e.target.files || [])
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
    submitError.value = e.message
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
                  <select v-model="row.model">
                    <option v-for="m in models" :key="m.name" :value="m.name">
                      {{ m.name }}
                    </option>
                  </select>
                </td>
                <td>
                  <select v-model="row.role">
                    <option value="default">default</option>
                    <option value="skeptic">skeptic</option>
                    <option value="advocate">advocate</option>
                    <option value="domain-expert">domain expert</option>
                  </select>
                </td>
                <td>
                  <input
                    type="number"
                    v-model="row.temp"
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
                    aria-label="Remove member"
                  >×</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="add-member-row">
          <button type="button" class="add-member-btn" @click="addMember">+ Add member</button>
          <span class="form-meter">
            <strong>{{ memberCount }}</strong> member{{ memberCount === 1 ? '' : 's' }}
          </span>
        </div>
      </fieldset>

      <fieldset>
        <legend>Council options</legend>
        <label>
          <input type="checkbox" v-model="devilsAdvocate" />
          Devil's advocate
          <InfoButton>
            One random member gets a steelman-the-opposition system prompt and is excluded from the
            consensus check. Helps prevent groupthink.
          </InfoButton>
        </label>
      </fieldset>

      <fieldset>
        <legend>
          Files
          <InfoButton>
            Optional. PDFs, images (jpg/png), and text/markdown files are supported.
            Up to 100 MB per file, 400 MB total.
          </InfoButton>
        </legend>
        <input
          type="file"
          multiple
          accept=".pdf,.png,.jpg,.jpeg,.txt,.md,.docx,.html,.htm"
          @change="onFilesChange"
        />
        <p class="form-meter">
          <span v-if="files.length === 0">No files attached</span>
          <span v-else><strong>{{ files.length }}</strong> file{{ files.length === 1 ? '' : 's' }} attached</span>
        </p>
      </fieldset>

      <fieldset>
        <legend>
          File mode
          <InfoButton>
            <strong>Normalize:</strong> PDFs are extracted to text + page images locally; every LLM sees
            the exact same input.<br /><br />
            <strong>Native passthrough:</strong> each LLM receives the original PDF if its API supports
            it (Claude, Gemini); OpenAI/Grok skip native PDFs.
          </InfoButton>
        </legend>
        <label>
          <input type="radio" v-model="normalizeMode" value="normalize" />
          Normalize (fair comparison)
        </label>
        <label>
          <input type="radio" v-model="normalizeMode" value="native" />
          Native passthrough
        </label>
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

      <button type="submit" :disabled="!canSubmit">
        <span v-if="submitting">Convening...</span>
        <span v-else>Convene the council</span>
      </button>
      <div v-if="submitError" class="error-banner" role="alert">{{ submitError }}</div>
    </form>
  </section>
</template>

<style scoped>
.error-banner {
  padding: 0.75rem 1rem;
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid var(--danger);
  border-radius: 8px;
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
  font-size: 0.74rem;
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
  font-size: 0.85rem;
  color: var(--text-muted);
  font-weight: 500;
}

.col-action { width: 3rem; text-align: right; }

.row-remove {
  width: 1.9rem;
  height: 1.9rem;
  padding: 0;
  border-radius: 6px;
  background: transparent;
  border: 1px solid transparent;
  color: var(--text-faint);
  font-size: 1.2rem;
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
  border-radius: 8px;
  font-size: 0.9rem;
  font-weight: 500;
}

.add-member-btn:hover {
  background: var(--primary-soft);
  border-style: solid;
}

.form-meter { font-size: 0.85rem; color: var(--text-muted); }
.form-meter strong { color: var(--text); }

/* ---- Roles help expandable ---- */
.roles-help {
  margin: 0.5rem 0 1rem;
  padding: 0.6rem 0.85rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
}

.roles-help summary {
  cursor: pointer;
  font-weight: 600;
  font-size: 0.9rem;
  color: var(--primary);
  list-style: none;
  display: flex;
  align-items: center;
  gap: 0.4rem;
}

.roles-help summary::before {
  content: '▸';
  display: inline-block;
  font-size: 0.7rem;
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
  font-size: 0.9rem;
  line-height: 1.55;
}

.roles-list dd em {
  display: block;
  font-style: normal;
  font-size: 0.8rem;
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
  border-radius: 0 6px 6px 0;
  font-style: italic;
  color: var(--text);
  font-size: 0.9rem;
}

.role-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.18rem 0.6rem;
  border-radius: 999px;
  font-size: 0.78rem;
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
  border-radius: 8px;
}
.advanced-overrides summary {
  cursor: pointer;
  font-weight: 600;
  font-size: 0.9rem;
  color: var(--primary);
  user-select: none;
}
.advanced-overrides .meta {
  margin: 0.55rem 0 0.85rem;
  color: var(--text-muted);
  font-size: 0.85rem;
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
  font-size: 0.88rem;
}
.overrides-grid input,
.overrides-grid select {
  font-family: inherit;
  font-size: 0.9rem;
  padding: 0.4rem 0.55rem;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  color: var(--text);
}
.overrides-grid input::placeholder { color: var(--text-faint); }
.overrides-grid .meta.hint {
  margin: 0.25rem 0 0;
  font-size: 0.78rem;
  color: var(--text-muted);
  font-style: italic;
}
.override-error {
  margin: 0.85rem 0 0;
  padding: 0.55rem 0.75rem;
  background: var(--warning-soft);
  border-left: 3px solid var(--warning);
  border-radius: 0 6px 6px 0;
  font-size: 0.88rem;
  color: var(--text);
}
</style>
