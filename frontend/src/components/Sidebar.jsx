import { useState, useEffect } from 'react'
import { NavLink } from 'react-router-dom'
import forestBg from '../assets/sidebar-forest.png'
import { getAlerts } from '../services/api'

const DEMO = import.meta.env.VITE_DEMO === '1'

const links = [
  { 
    to: '/', 
    label: 'Command Center', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z" />
      </svg>
    ) 
  },
  { 
    to: '/prediction', 
    label: 'Risk Prediction', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
      </svg>
    ) 
  },
  { 
    to: '/map', 
    label: 'Live Risk Map', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l5.447 2.724A1 1 0 0021 18.618V7.842a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" />
      </svg>
    ) 
  },
  { 
    to: '/prevention', 
    label: 'Prevention Center', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
      </svg>
    ) 
  },
  { 
    to: '/alerts', 
    label: 'Alerts', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
      </svg>
    ) 
  },
  { 
    to: '/blockchain', 
    label: 'Blockchain Records', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1" />
      </svg>
    ) 
  },
  { 
    to: '/monitoring', 
    label: 'Monitoring Control', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
      </svg>
    ) 
  },
  { 
    to: '/reports', 
    label: 'Citizen Reports', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
      </svg>
    ) 
  },
  { 
    to: '/intelligence', 
    label: 'Emergency Intelligence', 
    icon: (
      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
      </svg>
    ) 
  },
]

export default function Sidebar({ isOpen, onClose }) {
  const [alertCount, setAlertCount] = useState(null)

  useEffect(() => {
    let mounted = true
    getAlerts()
      .then((data) => { if (mounted && Array.isArray(data)) setAlertCount(data.length) })
      .catch(() => {})
    const interval = setInterval(() => {
      getAlerts().then((data) => { if (mounted && Array.isArray(data)) setAlertCount(data.length) }).catch(() => {})
    }, 15000)
    return () => { mounted = false; clearInterval(interval) }
  }, [])

  return (
    <>
      {/* Mobile Backdrop Overlay */}
      {isOpen && (
        <div 
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm lg:hidden transition-opacity"
          onClick={onClose}
        />
      )}

      {/* Sidebar Container */}
      <aside 
        className={`fixed top-0 bottom-0 left-0 z-50 w-64 shrink-0 bg-[#052E16] text-white flex flex-col justify-between overflow-hidden shadow-2xl transition-transform duration-300 lg:static lg:translate-x-0 ${
          isOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {/* Background image in lower section with dark gradient overlays */}
        <div 
          className="absolute inset-0 z-0 bg-cover bg-bottom bg-no-repeat opacity-40 pointer-events-none" 
          style={{ backgroundImage: `url(${forestBg})` }}
        >
          <div className="absolute inset-0 bg-gradient-to-b from-[#052E16] via-[#052E16]/85 to-[#052E16]/40" />
        </div>

        {/* Top Header Branding & Navigation */}
        <div className="relative z-10 p-5 flex-1 flex flex-col">
          {/* Header Brand */}
          <div className="mb-8 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-forest-primary text-white shadow-md text-xl">
                🌲
              </div>
              <div>
                <h2 className="font-display font-extrabold text-base tracking-tight text-white leading-tight">
                  FOREST FIRE WATCH
                </h2>
                <p className="text-[11px] text-emerald-200/80 font-medium leading-tight">
                  AI Prediction & Security
                </p>
              </div>
            </div>

            {/* Mobile close button */}
            {onClose && (
              <button 
                onClick={onClose} 
                className="p-1 rounded-lg text-emerald-200 hover:text-white hover:bg-white/10 lg:hidden"
                aria-label="Close sidebar"
              >
                <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            )}
          </div>

          {/* Nav Items */}
          <nav className="space-y-1.5 flex-1">
            {links.map((l) => (
              <NavLink
                key={l.to}
                to={l.to}
                end={l.to === '/'}
                onClick={() => onClose && onClose()}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition-all duration-150 ${
                    isActive 
                      ? 'bg-forest-primary text-white shadow-md font-semibold ring-1 ring-white/20' 
                      : 'text-emerald-100/80 hover:bg-white/10 hover:text-white'
                  }`
                }
              >
                <span className="shrink-0">{l.icon}</span>
                <span className="truncate flex-1">{l.label}</span>
                {l.to === '/alerts' && alertCount !== null && alertCount > 0 && (
                  <span className="shrink-0 bg-risk-critical text-white text-[10px] font-bold min-w-[18px] h-[18px] px-1 rounded-full flex items-center justify-center">
                    {alertCount}
                  </span>
                )}
              </NavLink>
            ))}
          </nav>
        </div>

        {/* Footer info badge */}
        <div className="relative z-10 p-4 border-t border-emerald-800/40 bg-[#052E16]/80 backdrop-blur-sm">
          <div className="flex items-center gap-2 text-xs text-emerald-200/70 font-mono">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span>
            <span>{DEMO ? 'DEMO: SAMPLE DATA' : 'SYSTEM MONITORING ONLINE'}</span>
          </div>
        </div>
      </aside>
    </>
  )
}

