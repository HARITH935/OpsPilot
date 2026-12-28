import { readFileSync } from 'node:fs'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode, isPreview }) => {
  // loadEnv with prefix '' reads every variable of .env files, not only VITE_* ones (this file never reaches the browser)
  const env = loadEnv(mode, process.cwd(), '')
  const gateway = env.VITE_GATEWAY_URL || 'http://localhost:8080'

  return {
    // Relative asset paths: the same build works at the root of a domain and under /OpsPilot/ on GitHub Pages
    base: './',
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      // Browser -> Vite -> gateway. The page and the API then have one origin, so no CORS and the cookie just works.
      proxy: {
        '/api': gateway,
        '/auth': gateway,
        '/graphql': gateway,
        '/.well-known': gateway,
      },
    },
    // `vite preview` (the browser tests) sends the headers the page has on the cluster: a script or style they refuse
    // shows here, not only there
    preview: { headers: isPreview ? (JSON.parse(readFileSync('server/headers.json', 'utf8')) as Record<string, string>) : {} },
    test: { environment: 'node' }, // the logic is plain functions: no browser needed (no jsdom dependency)
  }
})
