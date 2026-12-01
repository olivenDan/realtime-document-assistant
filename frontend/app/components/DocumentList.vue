<script setup lang="ts">
const { state, notify } = useLive()
const ACCEPTED = /\.(pdf|docx|odt|txt)$/i
const ICONS: Record<string, string> = { pdf: '📄', docx: '📝', odt: '📃', txt: '🗒️' }
const api = useApi()
const view = useView()
const highlights = useHighlights()
const dragging = ref(false)
const uploading = ref(false)
const input = ref<HTMLInputElement>()

async function importFiles(files: FileList | File[] | null | undefined) {
  const all = Array.from(files ?? [])
  const list = all.filter(file => ACCEPTED.test(file.name))
  const skipped = all.filter(file => !ACCEPTED.test(file.name))
  if (skipped.length) notify(`Nicht importiert (nur PDF, DOCX, ODT, TXT): ${skipped.map(f => f.name).join(', ')}`)
  if (!list.length) return
  uploading.value = true
  await api.upload(list)
  uploading.value = false
}

function drop(event: DragEvent) {
  dragging.value = false
  importFiles(event.dataTransfer?.files)
}

async function remove(id: string, name: string) {
  if (confirm(`„${name}“ aus dem Assistenten entfernen?`)) await api.removeDocument(id)
}

// Number of highlighted passages per document, and the hits of the shown document (navigation).
const hitsPerDocument = computed(() => {
  const counts: Record<string, number> = {}
  for (const segmentId of Object.keys(highlights.value)) {
    const documentId = segmentId.split(':')[0]
    counts[documentId] = (counts[documentId] ?? 0) + 1
  }
  return counts
})

const navigation = computed(() => {
  const result = state.value.results[0]
  return result ? result.matches.filter(m => m.document_id === view.value.documentId) : []
})

function show(id: string) {
  view.value.documentId = id
  view.value.follow = false
}
</script>

<template>
  <section class="panel" :class="{ dragging }" @dragover.prevent="dragging = true" @dragleave="dragging = false"
           @drop.prevent="drop">
    <header>
      Dokumente<span class="spacer" />
      <button :disabled="uploading" @click="input?.click()">{{ uploading ? 'Import…' : '+ Import' }}</button>
      <input ref="input" type="file" accept=".pdf,.docx,.odt,.txt" multiple hidden
             @change="importFiles(($event.target as HTMLInputElement).files)">
    </header>
    <div class="scroll">
      <p v-if="!state.documents.length" class="empty">
        PDF, Word (DOCX), LibreOffice (ODT) oder Text (TXT) hierher ziehen oder „Import“ wählen – z. B. Lebenslauf,
        Stellenanzeige, Notizen.
      </p>
      <ul>
        <li v-for="document in state.documents" :key="document.id"
            :class="{ active: document.id === view.documentId }" @click="show(document.id)">
          <span class="icon">{{ ICONS[document.kind] ?? '📄' }}</span>
          <span class="name" :title="document.name">{{ document.name }}</span>
          <span v-if="hitsPerDocument[document.id]" class="chip">{{ hitsPerDocument[document.id] }}</span>
          <button class="ghost remove" title="Entfernen" @click.stop="remove(document.id, document.name)">✕</button>
        </li>
      </ul>
      <div v-if="navigation.length" class="navigation">
        <div class="small muted">Treffer in diesem Dokument</div>
        <button v-for="match in navigation" :key="match.segment_id" class="hit"
                @click="view.focus = match.segment_id; view.follow = false">
          <span>{{ match.page !== null ? `S. ${match.page + 1}` : `Abs. ${(match.paragraph ?? 0) + 1}` }}</span>
          <span class="excerpt">{{ match.text }}</span>
          <span class="score">{{ Math.round(match.score * 100) }}</span>
        </button>
      </div>
    </div>
    <footer class="small">
      <label><input v-model="view.follow" type="checkbox"> dem Gespräch folgen</label>
    </footer>
  </section>
</template>

<style scoped>
.dragging { outline: 2px dashed var(--accent); }
.spacer { flex: 1; }
ul { list-style: none; margin: 0; padding: 6px; }
li { display: flex; align-items: center; gap: 8px; padding: 8px; border-radius: 8px; cursor: pointer; }
li:hover { background: var(--bg); }
li.active { background: var(--accent-soft); }
.name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chip { margin: 0; }
.remove { padding: 2px 6px; opacity: 0; }
li:hover .remove { opacity: 0.7; }
.navigation { padding: 6px 10px; display: flex; flex-direction: column; gap: 6px; }
.hit { display: grid; grid-template-columns: 44px 1fr 28px; gap: 6px; text-align: left; font-size: 12px; padding: 6px; }
.excerpt { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.score { color: var(--accent); font-weight: 600; text-align: right; }
footer { padding: 8px 12px; border-top: 1px solid var(--line); }
</style>
