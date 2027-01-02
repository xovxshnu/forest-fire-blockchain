import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, HashRouter } from 'react-router-dom'
import App from './App.jsx'
import DemoBanner from './demo/DemoBanner.jsx'
import './index.css'

const demo = import.meta.env.VITE_DEMO === '1'
// GitHub Pages cannot rewrite unknown paths to index.html, so the demo routes by #hash.
const Router = demo ? HashRouter : BrowserRouter
if (demo) {
  document.documentElement.classList.add('demo')
  import('./demo/demo.css')
}

// This is the one place index.html's <div id="root"> gets React content.
// BrowserRouter wraps everything so we can use page routing (/, /map, /alerts, etc.)
ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Router>
      <App />
      {demo && <DemoBanner />}
    </Router>
  </React.StrictMode>,
)
