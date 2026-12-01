import type { DocumentDetail } from '~/types'

/** REST calls to the backend; errors become readable messages. */
export function useApi() {
  const { notify } = useLive()

  async function call<T>(path: string, options: RequestInit = {}): Promise<T | null> {
    try {
      const response = await fetch(path, options)
      if (!response.ok) {
        let detail = response.statusText
        try { detail = (await response.json()).detail ?? detail } catch { /* not JSON */ }
        notify(typeof detail === 'string' ? detail : JSON.stringify(detail))
        return null
      }
      const type = response.headers.get('content-type') ?? ''
      return (type.includes('json') ? await response.json() : await response.text()) as T
    } catch (error) {
      notify(`Keine Verbindung zum Assistenten (${error})`)
      return null
    }
  }

  const json = (method: string, body?: unknown): RequestInit => ({
    method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
  })

  const details = useState<Record<string, DocumentDetail>>('document-details', () => ({}))

  async function documentDetail(id: string): Promise<DocumentDetail | null> {
    if (!details.value[id]) {
      const found = await call<DocumentDetail>(`/api/documents/${id}`)
      if (found) details.value[id] = found
    }
    return details.value[id] ?? null
  }

  return {
    call,
    documentDetail,
    upload: (files: File[]) => {
      const form = new FormData()
      files.forEach(file => form.append('files', file))
      return call<unknown[]>('/api/documents', { method: 'POST', body: form })
    },
    removeDocument: (id: string) => { delete details.value[id]; return call(`/api/documents/${id}`, { method: 'DELETE' }) },
    sources: () => call<{ sources: any[]; suggested: { name: string; speaker: string }[] }>('/api/audio/sources'),
    start: (sources: { name: string; speaker: string }[]) => call('/api/session/start', json('POST', { sources })),
    startFile: (audio_file: string) => call('/api/session/start', json('POST', { audio_file })),
    stop: () => call('/api/session/stop', json('POST')),
    clear: () => call('/api/transcript/clear', json('POST')),
    settings: () => call<Record<string, any>>('/api/settings'),
    saveSettings: (changes: Record<string, unknown>) => call<Record<string, any>>('/api/settings', json('PUT', changes)),
  }
}
