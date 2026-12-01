<script setup lang="ts">
const { state, send } = useLive()
const view = useView()
const query = ref('')

const latest = computed(() => state.value.results[0])
const insight = computed(() => state.value.insights.find(i => i.utterance_id === latest.value?.utterance_id))
const names = computed(() => Object.fromEntries(state.value.documents.map(d => [d.id, d.name])))

function open(documentId: string, segmentId: string) {
  view.value.documentId = documentId
  view.value.focus = segmentId
  view.value.follow = false
}

function search() {
  if (!query.value.trim()) return
  send({ type: 'search', text: query.value.trim() })
  query.value = ''
}
</script>

<template>
  <section class="panel">
    <header>Antwortbausteine</header>
    <form class="search" @submit.prevent="search">
      <input v-model="query" placeholder="Selbst suchen, z. B. „Gehaltsvorstellung“">
      <button type="submit" :disabled="!query.trim()">Suchen</button>
    </form>
    <div class="scroll body">
      <p v-if="!latest" class="empty">Passende Stellen aus Ihren Dokumenten erscheinen hier, sobald eine Frage oder ein
        Thema erkannt wird.</p>
      <template v-else>
        <div class="query small">
          <b :class="`speaker-${latest.speaker}`">{{ latest.speaker }}</b>
          <span v-if="latest.is_question" class="chip">Frage</span>
          <div class="muted">„{{ latest.query }}“</div>
        </div>
        <div v-if="insight" class="insight">
          <div class="small muted">Stichpunkte ({{ insight.via }})</div>
          <ul><li v-for="point in insight.points" :key="point">{{ point }}</li></ul>
        </div>
        <p v-if="!latest.matches.length" class="small muted">Keine passende Stelle über dem Schwellwert.</p>
        <button v-for="(match, rank) in latest.matches" :key="match.segment_id" class="match" :class="{ top: rank === 0 }"
                @click="open(match.document_id, match.segment_id)">
          <div class="head small">
            <span class="name">{{ names[match.document_id] ?? 'Dokument' }}</span>
            <span class="muted">{{ match.page !== null ? `S. ${match.page + 1}` : `Abs. ${(match.paragraph ?? 0) + 1}` }}</span>
            <span class="spacer" />
            <span class="bar"><span :style="{ width: `${Math.round(match.score * 100)}%` }" /></span>
            <span class="score">{{ Math.round(match.score * 100) }}</span>
          </div>
          <div class="text">{{ match.text }}</div>
        </button>
      </template>
    </div>
  </section>
</template>

<style scoped>
.search { display: flex; gap: 6px; padding: 8px 12px; border-bottom: 1px solid var(--line); }
.search input { flex: 1; min-width: 0; }
.body { padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.query .chip { margin: 0 0 0 6px; }
.insight { background: var(--accent-soft); border-radius: 8px; padding: 8px 10px; }
.insight ul { margin: 4px 0 0; padding-left: 18px; }
.match { text-align: left; display: flex; flex-direction: column; gap: 4px; padding: 8px 10px; }
.match.top { border-color: var(--accent); background: var(--accent-soft); }
.head { display: flex; align-items: center; gap: 8px; }
.name { font-weight: 600; max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spacer { flex: 1; }
.bar { width: 60px; height: 5px; background: var(--line); border-radius: 3px; overflow: hidden; }
.bar span { display: block; height: 100%; background: var(--accent); }
.score { font-weight: 700; color: var(--accent); width: 24px; text-align: right; }
.text { font-size: 13px; line-height: 1.45; }
</style>
