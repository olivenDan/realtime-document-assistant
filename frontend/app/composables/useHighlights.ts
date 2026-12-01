/**
 * Which passages are highlighted, and how strongly: the matches of the last utterances, the newest
 * strongest; a passage found again keeps its highest strength. ``focus`` is the passage the user
 * clicked (or the best new match), the viewer scrolls to it.
 */
export interface Highlight { score: number; age: number; best: boolean }

export function useView() {
  return useState('view', () => ({
    documentId: '' as string,
    focus: '' as string, // segment id
    follow: true, // jump to the best new match automatically
  }))
}

export function useHighlights() {
  const { state } = useLive()
  return computed(() => {
    const found: Record<string, Highlight> = {}
    state.value.results.forEach((result, age) => {
      result.matches.forEach((match, rank) => {
        const strength = match.score * (1 - age * 0.15)
        const previous = found[match.segment_id]
        if (!previous || strength > previous.score * (1 - previous.age * 0.15)) {
          found[match.segment_id] = { score: match.score, age, best: age === 0 && rank === 0 }
        }
      })
    })
    return found
  })
}

/** Background of a highlight: amber, stronger for higher relevance, fading with age. */
export function highlightColor(h: Highlight): string {
  const alpha = Math.max(0.12, (0.2 + 0.5 * h.score) * (1 - h.age * 0.15))
  return `rgba(255, 176, 0, ${alpha.toFixed(2)})`
}
