import type { DocumentInfo, Insight, MatchResult, Status, Utterance } from '~/types'

/** Live state of the assistant, fed by the WebSocket /ws (reconnects by itself). */
export interface LiveState {
  connected: boolean
  status: Status
  documents: DocumentInfo[]
  transcript: Utterance[]
  partials: Record<string, { speaker: string; text: string }>
  topics: { term: string; weight: number }[]
  questions: { text: string; speaker: string; time: number }[]
  results: MatchResult[] // newest first
  insights: Insight[]
  levels: Record<string, { level: number; speaking: boolean }>
  errors: { id: number; message: string }[]
}

const emptyStatus: Status = {
  recording: false, transcription: 'idle', message: 'Verbinde…', indexing: false, documents_ready: false,
  model: '', latency: 0, pending: 0,
}

let socket: WebSocket | null = null
let retry = 0
let errorId = 0

export function useLive() {
  const state = useState<LiveState>('live', () => ({
    connected: false, status: { ...emptyStatus }, documents: [], transcript: [], partials: {}, topics: [],
    questions: [], results: [], insights: [], levels: {}, errors: [],
  }))

  function notify(message: string) {
    const id = ++errorId
    state.value.errors.push({ id, message })
    setTimeout(() => { state.value.errors = state.value.errors.filter(e => e.id !== id) }, 8000)
  }

  function handle(event: { type: string; data: any }) {
    const s = state.value
    const d = event.data
    switch (event.type) {
      case 'snapshot':
        s.status = d.status
        s.documents = d.documents
        s.transcript = d.transcript
        s.topics = d.topics.topics
        s.questions = d.topics.questions
        s.results = d.matches
        break
      case 'status': s.status = d; break
      case 'documents': s.documents = d; break
      case 'transcript.partial': s.partials[d.id] = { speaker: d.speaker, text: d.text }; break
      case 'transcript.final':
        delete s.partials[d.id]
        s.transcript.push(d)
        if (s.transcript.length > 500) s.transcript.splice(0, s.transcript.length - 500)
        break
      case 'topics': s.topics = d.topics; s.questions = d.questions; break
      case 'matches':
        s.results.unshift(d)
        if (s.results.length > 6) s.results.length = 6
        break
      case 'insight': s.insights.unshift(d); if (s.insights.length > 5) s.insights.length = 5; break
      case 'level': s.levels[d.speaker] = { level: d.level, speaking: d.speaking }; break
      case 'source_ended': notify('Die Audiodatei ist zu Ende gespielt.'); break
      case 'cleared':
        s.transcript = []; s.partials = {}; s.results = []; s.topics = []; s.questions = []; s.insights = []
        break
      case 'error': notify(d.message); break
    }
  }

  function connect() {
    if (import.meta.server || socket) return
    const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`
    socket = new WebSocket(url)
    socket.onopen = () => { state.value.connected = true; retry = 0 }
    socket.onmessage = message => handle(JSON.parse(message.data))
    socket.onclose = () => {
      state.value.connected = false
      socket = null
      setTimeout(connect, Math.min(10000, 500 * 2 ** retry++))
    }
    socket.onerror = () => socket?.close()
  }

  function send(message: object) {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
  }

  return { state, connect, send, notify }
}
