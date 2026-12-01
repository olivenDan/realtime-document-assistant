<script setup lang="ts">
const emit = defineEmits<{ settings: [] }>()
const { state } = useLive()
const api = useApi()
const pickerOpen = ref(false)
const busy = ref(false)

const status = computed(() => state.value.status)
const transcriptionLabel = computed(() => ({
  idle: 'Transkription wartet', loading: 'Modell wird geladen…', ready: 'Transkription aktiv', error: 'Transkription gestört',
} as Record<string, string>)[status.value.transcription] ?? status.value.transcription)

async function stop() {
  busy.value = true
  await api.stop()
  busy.value = false
}
</script>

<template>
  <header class="bar panel">
    <div class="title">
      <strong>Real-Time Document Assistant</strong>
      <span class="small muted">lokal · keine Audiospeicherung</span>
    </div>
    <div class="state">
      <span class="dot" :class="state.connected ? 'ok' : 'bad'" />
      <span class="small">{{ state.connected ? 'verbunden' : 'getrennt' }}</span>
    </div>
    <div class="state">
      <span class="dot" :class="status.recording ? 'rec' : 'off'" />
      <span>{{ status.recording ? 'Aufnahme läuft' : 'Keine Aufnahme' }}</span>
    </div>
    <div class="state" :class="{ warn: status.transcription === 'error' }">
      <span class="small">{{ transcriptionLabel }}</span>
      <span v-if="status.model" class="small muted">· Whisper {{ status.model }}</span>
      <span v-if="status.latency" class="small muted">· {{ status.latency }} s</span>
      <span v-if="status.pending > 1" class="small muted">· {{ status.pending }} in Warteschlange</span>
    </div>
    <div v-for="(meter, speaker) in state.levels" :key="speaker" class="meter" :title="`Pegel ${speaker}`">
      <span class="small" :class="`speaker-${speaker}`">{{ speaker }}</span>
      <span class="track"><span class="fill" :class="{ speaking: meter.speaking }"
                                :style="{ width: `${Math.round(meter.level * 100)}%` }" /></span>
    </div>
    <span class="message small muted">{{ status.indexing ? 'Dokumente werden vorbereitet…' : status.message }}</span>
    <span class="spacer" />
    <button v-if="!status.recording" class="primary" :disabled="!state.connected" @click="pickerOpen = true">
      ● Aufnahme starten
    </button>
    <button v-else class="danger" :disabled="busy" @click="stop">■ Aufnahme beenden</button>
    <button class="ghost" title="Einstellungen" @click="emit('settings')">⚙</button>
    <AudioSourcePicker v-if="pickerOpen" @close="pickerOpen = false" />
  </header>
</template>

<style scoped>
.bar { flex-direction: row; align-items: center; gap: 16px; padding: 8px 14px; flex-wrap: wrap; overflow: visible; }
.title { display: flex; flex-direction: column; }
.state { display: flex; align-items: center; gap: 6px; }
.state.warn { color: var(--bad); }
.dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; background: var(--muted); }
.dot.ok { background: var(--ok); }
.dot.bad { background: var(--bad); }
.dot.rec { background: var(--bad); animation: pulse 1.2s infinite; }
.meter { display: flex; align-items: center; gap: 6px; }
.track { width: 70px; height: 6px; background: var(--line); border-radius: 4px; overflow: hidden; }
.fill { display: block; height: 100%; background: var(--muted); transition: width 0.15s; }
.fill.speaking { background: var(--ok); }
.message { max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spacer { flex: 1; }
@keyframes pulse { 50% { opacity: 0.35; } }
</style>
