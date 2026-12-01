<script setup lang="ts">
import type { DocumentDetail, Segment } from '~/types'

const api = useApi()
const view = useView()
const highlights = useHighlights()
const detail = ref<DocumentDetail | null>(null)
const container = ref<HTMLElement>()

watch(() => view.value.documentId, async id => {
  detail.value = id ? await api.documentDetail(id) : null
}, { immediate: true })

// PDF: the highlighted passages per page; DOCX: the highlighted character ranges per paragraph.
const segmentsByPage = computed(() => {
  const pages: Record<number, Segment[]> = {}
  for (const segment of detail.value?.segments ?? []) {
    if (segment.page !== null && highlights.value[segment.id]) (pages[segment.page] ??= []).push(segment)
  }
  return pages
})

interface Piece { text: string; segment?: Segment }

function pieces(index: number, text: string): Piece[] {
  const marked = (detail.value?.segments ?? [])
    .filter(s => s.paragraph === index && highlights.value[s.id])
    .sort((a, b) => a.start - b.start)
  const result: Piece[] = []
  let position = 0
  for (const segment of marked) {
    if (segment.start > position) result.push({ text: text.slice(position, segment.start) })
    result.push({ text: text.slice(Math.max(position, segment.start), segment.end), segment })
    position = Math.max(position, segment.end)
  }
  if (position < text.length) result.push({ text: text.slice(position) })
  return result
}

function rectStyle(page: { width: number; height: number }, r: { x0: number; y0: number; x1: number; y1: number },
                   segment: Segment) {
  return {
    left: `${(r.x0 / page.width) * 100}%`, top: `${(r.y0 / page.height) * 100}%`,
    width: `${((r.x1 - r.x0) / page.width) * 100}%`, height: `${((r.y1 - r.y0) / page.height) * 100}%`,
    background: highlightColor(highlights.value[segment.id]!),
  }
}

// Scroll to the focused passage (clicked, or the best new match while following the conversation).
watch([() => view.value.focus, detail], async () => {
  await nextTick()
  const target = container.value?.querySelector<HTMLElement>(`[data-segment="${view.value.focus}"]`)
  target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
})
</script>

<template>
  <section class="panel">
    <header>
      <span>{{ detail?.name ?? 'Dokumentvorschau' }}</span>
      <span class="spacer" />
      <span v-if="detail" class="small muted">
        {{ detail.kind === 'pdf' ? `${detail.pages.length} Seite(n)` : `${detail.paragraphs.length} Absätze` }}
        · {{ detail.segments.length }} Abschnitte
      </span>
    </header>
    <div ref="container" class="scroll viewer">
      <p v-if="!detail" class="empty">Noch kein Dokument – links importieren.</p>
      <template v-else-if="detail.kind === 'pdf'">
        <div v-for="(page, number) in detail.pages" :key="number" class="page"
             :style="{ aspectRatio: `${page.width} / ${page.height}` }">
          <img :src="`/api/documents/${detail.id}/pages/${number}.png`" :alt="`Seite ${number + 1}`" loading="lazy">
          <template v-for="segment in segmentsByPage[number] ?? []" :key="segment.id">
            <div v-for="(rect, index) in segment.rects" :key="index" class="mark"
                 :class="{ best: highlights[segment.id]?.best, focus: segment.id === view.focus }"
                 :data-segment="index === 0 ? segment.id : undefined"
                 :title="`Relevanz ${Math.round((highlights[segment.id]?.score ?? 0) * 100)} %`"
                 :style="rectStyle(page, rect, segment)" />
          </template>
          <span class="page-number small muted">{{ number + 1 }}</span>
        </div>
      </template>
      <article v-else class="paragraphs" :class="{ plain: detail.kind === 'txt' }">
        <p v-for="(paragraph, index) in detail.paragraphs" :key="index"
           :class="{ heading: /^(heading|überschrift|title)/i.test(paragraph.style) }">
          <template v-for="(piece, p) in pieces(index, paragraph.text)" :key="p">
            <mark v-if="piece.segment" :data-segment="piece.segment.id"
                  :class="{ best: highlights[piece.segment.id]?.best, focus: piece.segment.id === view.focus }"
                  :style="{ background: highlightColor(highlights[piece.segment.id]!) }"
                  :title="`Relevanz ${Math.round((highlights[piece.segment.id]?.score ?? 0) * 100)} %`">{{ piece.text }}</mark>
            <template v-else>{{ piece.text }}</template>
          </template>
        </p>
      </article>
    </div>
  </section>
</template>

<style scoped>
.spacer { flex: 1; }
.viewer { padding: 16px; display: flex; flex-direction: column; align-items: center; gap: 16px; background: var(--bg); }
.page { position: relative; width: min(100%, 820px); background: #fff; box-shadow: 0 2px 10px rgba(0, 0, 0, 0.12); }
.page img { width: 100%; height: 100%; display: block; }
.mark { position: absolute; border-radius: 2px; mix-blend-mode: multiply; transition: background 0.4s; }
.mark.best { outline: 2px solid var(--accent); }
.mark.focus { box-shadow: 0 0 0 3px rgba(224, 123, 0, 0.45); }
.page-number { position: absolute; right: 8px; bottom: 6px; }
.paragraphs { width: min(100%, 820px); background: var(--panel); padding: 32px 40px; line-height: 1.6;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.12); }
.paragraphs p { margin: 0 0 10px; white-space: pre-wrap; }
.paragraphs .heading { font-weight: 700; font-size: 1.1em; margin-top: 16px; }
.paragraphs.plain { font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; font-size: 13px; }
mark { color: inherit; border-radius: 3px; padding: 1px 0; transition: background 0.4s; }
mark.best { outline: 2px solid var(--accent); }
mark.focus { box-shadow: 0 0 0 3px rgba(224, 123, 0, 0.45); }
</style>
