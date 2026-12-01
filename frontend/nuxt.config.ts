// The dashboard is a static single-page app (`npm run generate`), served by the Python backend
// on http://127.0.0.1:8765. In development (`npm run dev`) /api and /ws go to that backend.
export default defineNuxtConfig({
  compatibilityDate: '2026-11-01',
  ssr: false,
  devtools: { enabled: false },
  telemetry: false,
  css: ['~/assets/main.css'],
  app: {
    head: {
      title: 'Real-Time Document Assistant',
      htmlAttrs: { lang: 'de' },
      meta: [{ name: 'viewport', content: 'width=device-width, initial-scale=1' }],
    },
  },
  nitro: {
    devProxy: {
      '/api': { target: 'http://127.0.0.1:8765/api', changeOrigin: true },
      '/ws': { target: 'ws://127.0.0.1:8765/ws', ws: true },
    },
  },
})
