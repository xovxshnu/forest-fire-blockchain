import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Vite reads this file to know how to build/serve the app.
// The React plugin lets Vite understand JSX syntax.
export default defineConfig({
  plugins: [react()],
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
