export interface Rect { x0: number; y0: number; x1: number; y1: number }

export interface DocumentInfo {
  id: string
  name: string
  kind: 'pdf' | 'docx' | 'odt' | 'txt'
  pages: { width: number; height: number }[]
  imported: string
  segment_count?: number
}

export interface Segment {
  id: string
  text: string
  page: number | null
  rects: Rect[]
  paragraph: number | null
  start: number
  end: number
  context: string
}

export interface DocumentDetail extends DocumentInfo {
  paragraphs: { text: string; style: string }[]
  segments: Segment[]
}

export interface Match {
  document_id: string
  segment_id: string
  score: number
  similarity: number
  text: string
  page: number | null
  rects: Rect[]
  paragraph: number | null
  start: number
  end: number
}

export interface MatchResult {
  utterance_id: string
  speaker: string
  query: string
  is_question: boolean
  time: number
  matches: Match[]
}

export interface Utterance {
  id: string
  speaker: string
  text: string
  time: number
  duration: number
  questions: string[]
  keywords: string[]
}

export interface Status {
  recording: boolean
  transcription: string
  message: string
  indexing: boolean
  documents_ready: boolean
  model: string
  latency: number
  pending: number
  sources?: { name: string; speaker: string }[]
}

export interface Insight { utterance_id: string; question: string; points: string[]; via: string }

export interface AudioSource { name: string; description: string; kind: 'monitor' | 'input'; state: string; is_default: boolean }
