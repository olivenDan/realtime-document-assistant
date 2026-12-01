<script setup lang="ts">
const emit = defineEmits<{ close: [] }>()
const api = useApi()
const settings = ref<Record<string, any> | null>(null)
const saving = ref(false)

onMounted(async () => { settings.value = await api.settings() })

async function save() {
  if (!settings.value) return
  if (settings.value.claude_enabled && !confirm(
    'Mit Claude werden die gestellte Frage, die letzte Minute des Transkripts und die gefundenen Textstellen an ' +
    'Anthropic gesendet. Einschalten?')) return
  saving.value = true
  const { whisper_model, min_score, max_matches, claude_enabled, log_content, partial_results } = settings.value
  const saved = await api.saveSettings({ whisper_model, min_score: Number(min_score), max_matches: Number(max_matches),
    claude_enabled, log_content, partial_results })
  saving.value = false
  if (saved) emit('close')
}
</script>

<template>
  <div class="backdrop" @click.self="emit('close')">
    <div class="dialog panel">
      <header>Einstellungen<span class="spacer" /><button class="ghost" @click="emit('close')">✕</button></header>
      <div v-if="settings" class="body">
        <label>Spracherkennung (Whisper-Modell)
          <select v-model="settings.whisper_model">
            <option v-for="model in settings.whisper_models" :key="model" :value="model">{{ model }}</option>
          </select>
          <span class="small muted">„small“ ist auf diesem Rechner schneller als Echtzeit; größere Modelle erkennen
            genauer, liegen aber hinter dem Gespräch zurück. Gilt ab der nächsten Aufnahme.</span>
        </label>
        <label class="check"><input v-model="settings.partial_results" type="checkbox">
          Zwischenergebnisse anzeigen, während gesprochen wird (mehr CPU-Last)</label>
        <label>Mindest-Relevanz: {{ Math.round(settings.min_score * 100) }} %
          <input v-model.number="settings.min_score" type="range" min="0.2" max="0.9" step="0.05">
        </label>
        <label>Höchstens so viele Treffer je Frage
          <input v-model.number="settings.max_matches" type="number" min="1" max="30">
        </label>
        <fieldset>
          <legend>Datenschutz</legend>
          <p class="small muted">Audio wird nie gespeichert. Modelle laufen lokal ({{ settings.embedding_model }}).</p>
          <label class="check"><input v-model="settings.log_content" type="checkbox">
            Transkripttext ins Logfile schreiben (zur Fehlersuche)</label>
          <label class="check"><input v-model="settings.claude_enabled" type="checkbox">
            Claude für Antwort-Stichpunkte nutzen (sendet Text an Anthropic)</label>
        </fieldset>
      </div>
      <p v-else class="body muted">Lädt…</p>
      <footer>
        <span class="spacer" />
        <button @click="emit('close')">Abbrechen</button>
        <button class="primary" :disabled="!settings || saving" @click="save">Speichern</button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); display: grid; place-items: center; z-index: 20; }
.dialog { width: min(560px, 94vw); max-height: 88vh; }
.body { padding: 14px 18px; display: flex; flex-direction: column; gap: 14px; overflow-y: auto; }
label { display: flex; flex-direction: column; gap: 4px; }
label.check { flex-direction: row; align-items: center; gap: 8px; }
fieldset { border: 1px solid var(--line); border-radius: 8px; display: flex; flex-direction: column; gap: 8px; }
footer { display: flex; gap: 8px; padding: 10px 16px; border-top: 1px solid var(--line); }
.spacer { flex: 1; }
</style>
