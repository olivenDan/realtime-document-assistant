<script setup lang="ts">
const { state, connect } = useLive()
const view = useView()
const settingsOpen = ref(false)

onMounted(connect)

// The first document is shown until the user picks another one.
watch(() => state.value.documents, documents => {
  if (!documents.some(d => d.id === view.value.documentId)) view.value.documentId = documents[0]?.id ?? ''
}, { immediate: true })

// Follow the conversation: show the document of the best new match.
watch(() => state.value.results[0], result => {
  const best = result?.matches[0]
  if (best && view.value.follow) {
    view.value.documentId = best.document_id
    view.value.focus = best.segment_id
  }
})
</script>

<template>
  <div class="layout">
    <StatusBar @settings="settingsOpen = true" />
    <main class="columns">
      <DocumentList class="left" />
      <DocumentViewer class="middle" />
      <aside class="right">
        <TranscriptPanel class="transcript" />
        <TopicsPanel class="topics" />
        <AnswerSnippets class="answers" />
      </aside>
    </main>
    <SettingsDialog v-if="settingsOpen" @close="settingsOpen = false" />
    <div class="toasts">
      <div v-for="error in state.errors" :key="error.id" class="toast">{{ error.message }}</div>
    </div>
  </div>
</template>

<style scoped>
.layout { height: 100vh; display: flex; flex-direction: column; gap: 10px; padding: 10px; }
.columns {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(220px, 260px) minmax(0, 1fr) minmax(320px, 400px);
  gap: 10px;
}
.right { display: grid; grid-template-rows: minmax(0, 1.3fr) auto minmax(0, 1fr); gap: 10px; min-height: 0; }
.toasts { position: fixed; right: 16px; bottom: 16px; display: flex; flex-direction: column; gap: 8px; z-index: 30; }
.toast {
  background: var(--bad); color: #fff; padding: 10px 14px; border-radius: 8px; max-width: 420px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.2);
}
@media (max-width: 1100px) {
  .columns { grid-template-columns: 1fr; grid-auto-rows: minmax(320px, auto); overflow-y: auto; }
  .right { grid-template-rows: 360px auto 360px; }
}
</style>
