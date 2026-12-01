<script setup lang="ts">
const { state } = useLive()
</script>

<template>
  <section class="panel">
    <header>Themen &amp; Fragen</header>
    <div class="body">
      <div v-if="state.topics.length" class="topics">
        <span v-for="topic in state.topics" :key="topic.term" class="chip"
              :style="{ fontSize: `${11 + topic.weight * 5}px`, opacity: 0.55 + topic.weight * 0.45 }">
          {{ topic.term }}
        </span>
      </div>
      <p v-else class="small muted">Erkannte Schlüsselbegriffe erscheinen hier.</p>
      <ul v-if="state.questions.length" class="questions">
        <li v-for="question in state.questions.slice(0, 3)" :key="question.time + question.text">
          <span class="small" :class="`speaker-${question.speaker}`">❓</span> {{ question.text }}
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.body { padding: 10px 12px; max-height: 190px; overflow-y: auto; }
.questions { list-style: none; padding: 0; margin: 6px 0 0; display: flex; flex-direction: column; gap: 4px; }
.questions li { font-size: 13px; }
</style>
