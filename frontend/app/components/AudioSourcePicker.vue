<script setup lang="ts">
import type { AudioSource } from '~/types'

const emit = defineEmits<{ close: [] }>()
const api = useApi()
const sources = ref<AudioSource[]>([])
const chosen = ref<Record<string, string>>({}) // source name -> speaker ("" = not used)
const loading = ref(true)
const audioFile = ref('')
const STORAGE = 'rtda-sources'

onMounted(async () => {
  const found = await api.sources()
  loading.value = false
  if (!found) return
  sources.value = found.sources
  let remembered: Record<string, string> | null = null
  try { remembered = JSON.parse(localStorage.getItem(STORAGE) ?? 'null') } catch { /* private mode */ }
  const known = new Set(found.sources.map(s => s.name))
  if (remembered && Object.keys(remembered).some(name => known.has(name) && remembered![name])) {
    chosen.value = Object.fromEntries(Object.entries(remembered).filter(([name]) => known.has(name)))
  } else {
    chosen.value = Object.fromEntries(found.suggested.map(s => [s.name, s.speaker]))
  }
})

const selection = computed(() => Object.entries(chosen.value).filter(([, speaker]) => speaker)
  .map(([name, speaker]) => ({ name, speaker })))

async function start() {
  try { localStorage.setItem(STORAGE, JSON.stringify(chosen.value)) } catch { /* private mode */ }
  if (await api.start(selection.value)) emit('close')
}

async function playFile() {
  if (audioFile.value.trim() && await api.startFile(audioFile.value.trim())) emit('close')
}
</script>

<template>
  <div class="backdrop" @click.self="emit('close')">
    <div class="dialog panel">
      <header>Audioquellen wählen<span class="spacer" /><button class="ghost" @click="emit('close')">✕</button></header>
      <div class="body">
        <p class="small muted">
          Für Teams, Zoom, Meet & Co.: die <b>Ausgabe</b> (Lautsprecher oder Headset), über die das Gespräch
          zu hören ist, als „Gegenüber“ wählen – unter Linux heißt sie „Monitor of …“, unter Windows
          „… (Wiedergabe)“. Das Mikrofon als „Ich“. Der Ton wird nur im Arbeitsspeicher verarbeitet und nicht
          gespeichert.
        </p>
        <p v-if="loading" class="muted">Quellen werden gesucht…</p>
        <table v-else>
          <tr v-for="source in sources" :key="source.name">
            <td>
              <span class="kind">{{ source.kind === 'monitor' ? '🔊 Ausgabe (was Lautsprecher / Headset abspielen)' : '🎤 Mikrofon' }}</span>
              <div>{{ source.description }} <span v-if="source.is_default" class="chip">Standard</span></div>
            </td>
            <td>
              <select v-model="chosen[source.name]">
                <option value="">nicht verwenden</option>
                <option value="Gegenüber">Gegenüber</option>
                <option value="Ich">Ich</option>
              </select>
            </td>
          </tr>
        </table>
        <details class="small">
          <summary>Audiodatei statt Live-Quelle (Test / Demo)</summary>
          <div class="file">
            <input v-model="audioFile" placeholder="/pfad/zur/datei.wav" />
            <button :disabled="!audioFile.trim()" @click="playFile">Abspielen</button>
          </div>
        </details>
      </div>
      <footer>
        <span class="small muted">{{ selection.length }} Quelle(n) gewählt</span>
        <span class="spacer" />
        <button @click="emit('close')">Abbrechen</button>
        <button class="primary" :disabled="!selection.length" @click="start">Aufnahme starten</button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); display: grid; place-items: center; z-index: 20; }
.dialog { width: min(640px, 94vw); max-height: 86vh; }
.body { padding: 12px 16px; overflow-y: auto; }
table { width: 100%; border-collapse: collapse; }
td { padding: 8px 4px; border-bottom: 1px solid var(--line); vertical-align: middle; }
td:last-child { width: 170px; text-align: right; }
.kind { font-size: 11px; color: var(--muted); }
.file { display: flex; gap: 8px; margin-top: 8px; }
.file input { flex: 1; }
footer { display: flex; align-items: center; gap: 8px; padding: 10px 16px; border-top: 1px solid var(--line); }
.spacer { flex: 1; }
</style>
