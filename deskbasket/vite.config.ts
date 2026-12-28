import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import { readMode } from './tools/mode.ts'

// The font's licence has to travel with every copy of the font
const fontLicence: Plugin = {
  name: 'font-licence',
  generateBundle() {
    this.emitFile({ type: 'asset', fileName: 'assets/manrope-OFL.txt', source: readFileSync(join(import.meta.dirname, 'src/fonts/OFL.txt')) })
  },
}

export default defineConfig(({ mode }) => {
  // From the command line (npm run build:demo) or a .env file. Neither: this stops the build, there is no default
  readMode(loadEnv(mode, import.meta.dirname, 'VITE_').VITE_DESKBASKET_MODE)

  return {
    base: './', // relative addresses: the same files work at any address, also under /OpsPilot/
    plugins: [react(), tailwindcss(), fontLicence],
    build: {
      rolldownOptions: {
        input: ['index.html', 'shop/index.html'], // two pages: the first page and the shop
        output: { comments: { legal: true } }, // the copyright notices stay in the scripts, as GSAP's licence asks…
      },
      license: { fileName: 'licenses.md' }, // …and every library that ships is listed with its whole licence
    },
    server: {
      port: 5273, // not 5173: that is OpsPilot's own page
      strictPort: true,
      proxy: { '/api': 'http://localhost:8080' }, // live mode while developing: the backend's gateway
    },
    test: { environment: 'node', include: ['src/**/*.test.ts', 'tools/**/*.test.ts'] },
  }
})
