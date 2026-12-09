<script setup>
import { computed } from 'vue'
import { parseStructuredOpinion } from './firstOpinionStructured.ts'
import { renderMarkdown } from '../../markdown'

const props = defineProps({
  // Raw first-opinion content from the DB. May be the new structured
  // JSON-fenced shape, a legacy improvised JSON shape, or free prose.
  content: { type: String, required: true },
})

const structured = computed(() => parseStructuredOpinion(props.content))
</script>

<template>
  <div v-if="structured" class="first-opinion-structured">
    <div class="position-block">
      <span class="label">Position</span>
      <p class="position">{{ structured.position }}</p>
    </div>
    <div v-if="structured.pros.length > 0 || structured.cons.length > 0" class="pros-cons">
      <div v-if="structured.pros.length > 0" class="pros">
        <span class="label">Why they picked it</span>
        <ul>
          <li v-for="(p, i) in structured.pros" :key="`p-${i}`">{{ p }}</li>
        </ul>
      </div>
      <div v-if="structured.cons.length > 0" class="cons">
        <span class="label">What they conceded</span>
        <ul>
          <li v-for="(c, i) in structured.cons" :key="`c-${i}`">{{ c }}</li>
        </ul>
      </div>
    </div>
    <div v-if="structured.free_text" class="reasoning">
      <span class="label">Reasoning</span>
      <div class="md" v-html="renderMarkdown(structured.free_text)"></div>
    </div>
  </div>
  <!-- Legacy / unparseable: render as sanitized Markdown (raw HTML is escaped). -->
  <div v-else class="first-opinion-raw md" v-html="renderMarkdown(content || '(no content)')"></div>
</template>

<style scoped>
.first-opinion-structured {
  display: flex;
  flex-direction: column;
  gap: 1rem;
  padding: 0.25rem 0;
}

.label {
  display: block;
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-muted);
  margin-bottom: 0.35rem;
}

.position {
  margin: 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
}

.pros-cons {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1rem;
}
@media (max-width: 640px) {
  .pros-cons { grid-template-columns: 1fr; }
}

.pros, .cons {
  padding: 0.6rem 0.85rem;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  background: var(--surface-2);
}
.pros { border-left: 3px solid var(--success); }
.cons { border-left: 3px solid var(--warning); }

.pros ul, .cons ul {
  margin: 0;
  padding-left: 1.1rem;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--text);
}
.pros li, .cons li { margin: 0.15rem 0; }

.reasoning .md {
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--text);
}

.first-opinion-raw {
  padding: 0.5rem 0;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--text);
}
</style>
