import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Vite reads this file to know how to build/serve the app.
// The React plugin lets Vite understand JSX syntax.

// The static demo (VITE_DEMO=1) is served from a GitHub Pages project path.
const demo = process.env.VITE_DEMO === '1'
const demoPages = {
  name: 'demo-pages',
  // An empty favicon avoids a 404 at the site root.
  transformIndexHtml: () => [{ tag: 'link', attrs: { rel: 'icon', href: 'data:,' }, injectTo: 'head' }],
  // Tells GitHub Pages to serve the files as they are.
  generateBundle() {
    this.emitFile({ type: 'asset', fileName: '.nojekyll', source: '' })
  },
}

export default defineConfig({
  plugins: [react(), demo && demoPages],
  base: demo ? '/forest-fire-blockchain/' : '/',
  // SPA: Vite preview already falls back to index.html for unknown paths
  // (including /report-fire). Static hosts still need a rewrite — see
  // frontend/public/_redirects.
  server: {
    port: 5173,
  },
  preview: {
    port: 4173,
    host: true,
    allowedHosts: ['rays-leo-brook-herbs.trycloudflare.com'],
  },
})
