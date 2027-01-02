// Demo only: lets a visitor edit a stored block and watch verification fail.
import { useState, useEffect } from 'react'

export default function TamperPanel({ onChange }) {
  const [tampered, setTampered] = useState(false)

  useEffect(() => {
    import('./store.js').then((store) => setTampered(store.isTampered()))
  }, [])

  const toggle = async () => {
    const store = await import('./store.js')
    if (tampered) store.restore()
    else store.tamper()
    setTampered(store.isTampered())
    onChange()
  }

  return (
    <div className="cmd-card flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
      <p className="text-sm text-forest-muted">
        Try it: change block #1 in this browser without re-hashing it, and the SHA-256 check fails.
        Ethereum is not available in the demo.
      </p>
      <button type="button" onClick={toggle} className="cmd-button-secondary shrink-0 text-sm">
        {tampered ? 'Restore block #1' : 'Tamper with block #1'}
      </button>
    </div>
  )
}
