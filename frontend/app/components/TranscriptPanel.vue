<script setup lang="ts">
const { state } = useLive()
const api = useApi()
const list = ref<HTMLElement>()
const stick = ref(true)

const time = (seconds: number) => new Date(seconds * 1000).toLocaleTimeString('de-DE')

watch(() => [state.value.transcript.length, Object.keys(state.value.partials).length], async () => {
  if (!stick.value) return
  await nextTick()
  list.value?.scrollTo({ top: list.value.scrollHeight })
})

function onScroll() {
  const el = list.value
  if (el) stick.value = el.scrollHeight - el.scrollTop - el.clientHeight < 40
}

async function clear() {
  if (confirm('Transkript, Themen und Treffer leeren?')) await api.clear()
}
</script>

<template>
  <section class="panel">
    <header>
      Live-Transkript<span class="spacer" />
      <a href="/api/transcript/export" class="small" title="Als Textdatei speichern (nur auf Knopfdruck)">Export</a>
      <button class="ghost small" @click="clear">Leeren</button>
    </header>
    <div ref="list" class="scroll lines" @scroll="onScroll">
      <p v-if="!state.transcript.length && !Object.keys(state.partials).length" class="empty">
        Das Gesagte erscheint hier, sobald die Aufnahme läuft.
      </p>
      <div v-for="line in state.transcript" :key="line.id" class="line" :class="{ question: line.questions.length }">
        <div class="meta small">
          <b :class="`speaker-${line.speaker}`">{{ line.speaker }}</b>
          <span class="muted">{{ time(line.time) }}</span>
          <span v-if="line.questions.length" class="chip">Frage</span>
        </div>
        <div>{{ line.text }}</div>
      </div>
      <div v-for="(partial, id) in state.partials" :key="id" class="line partial">
        <div class="meta small"><b :class="`speaker-${partial.speaker}`">{{ partial.speaker }}</b>
          <span class="muted">spricht…</span></div>
        <div>{{ partial.text }}</div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.spacer { flex: 1; }
header a { color: var(--accent); text-decoration: none; }
.lines { padding: 8px 12px; }
.line { padding: 6px 0; border-bottom: 1px dashed var(--line); }
.line.question { background: linear-gradient(90deg, var(--accent-soft), transparent 70%); padding-left: 6px; border-radius: 6px; }
.line.partial { opacity: 0.6; font-style: italic; }
.meta { display: flex; gap: 8px; align-items: center; }
.meta .chip { margin: 0; }
</style>
