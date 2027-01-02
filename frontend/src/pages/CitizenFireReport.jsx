// CitizenFireReport — PUBLIC mobile-first citizen fire reporting portal.
// Route: /report-fire. It is intentionally separate from the admin dashboard
// (no sidebar, no dashboard chrome) and is reused verbatim inside the
// operator "Preview Citizen Portal" phone frame on /reports.
//
// Honesty rules: coordinates come ONLY from the browser Geolocation API
// (never a fallback/hardcoded point), the image is a REAL user-selected file
// (never a placeholder), and the success screen uses the actual server
// reportId returned by the backend.
import { useState, useRef, useMemo } from 'react'
import * as api from '../services/api'

const DEMO = import.meta.env.VITE_DEMO === '1'
const MAX_IMAGE_BYTES = 10 * 1024 * 1024
const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/webp']

function humanMessage(err) {
  const raw = err && err.message ? String(err.message) : ''
  const low = raw.toLowerCase()
  if (low.includes('too large')) return 'Image is too large.'
  if (low.includes('unsupported image') || low.includes('image content')) {
    return 'Please select a valid JPG, PNG, or WebP image.'
  }
  if (low.includes('title')) return 'Please enter a report title.'
  if (low.includes('location')) return 'Please provide a valid location.'
  if (low.includes('failed to fetch') || low.includes('api error: 5')) {
    return 'Unable to submit the report. Please try again.'
  }
  return 'Unable to submit the report. Please try again.'
}

export default function CitizenFireReport() {
  const [location, setLocation] = useState({ state: 'idle', lat: null, lng: null, accuracy: null })
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [image, setImage] = useState({ file: null, previewUrl: null })
  const [imageError, setImageError] = useState(null)
  const [formError, setFormError] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [submitted, setSubmitted] = useState(null)
  const fileInputRef = useRef(null)
  const submitGuard = useRef(false)

  // Clean up the object URL on unmount / removal / replacement.
  const previewUrl = image.previewUrl

  // ---------------------------------------------------------------- GPS
  const requestLocation = () => {
    setFormError(null)
    if (typeof navigator === 'undefined' || !('geolocation' in navigator)) {
      setLocation({ state: 'unavailable', lat: null, lng: null, accuracy: null })
      return
    }
    setLocation({ state: 'getting', lat: null, lng: null, accuracy: null })
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocation({
          state: 'granted',
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          accuracy: pos.coords.accuracy ?? null,
        })
      },
      (err) => {
        // code 1 = permission denied; 2 = position unavailable; 3 = timeout
        setLocation({
          state: err && err.code === 1 ? 'denied' : 'unavailable',
          lat: null,
          lng: null,
          accuracy: null,
        })
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
    )
  }

  // ---------------------------------------------------------------- image
  const onImagePicked = (e) => {
    const file = e.target.files && e.target.files[0]
    if (!file) return
    setImageError(null)
    if (!ALLOWED_TYPES.includes(file.type)) {
      setImageError('Please select a JPG, PNG, or WebP image.')
      return
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setImageError('Image is too large.')
      return
    }
    if (previewUrl) URL.revokeObjectURL(previewUrl)
    const preview = URL.createObjectURL(file)
    setImage({ file, previewUrl: preview })
    e.target.value = ''
  }

  const removeImage = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl)
    setImage({ file: null, previewUrl: null })
    setImageError(null)
  }

  const resetForm = () => {
    removeImage()
    setTitle('')
    setDescription('')
    setLocation({ state: 'idle', lat: null, lng: null, accuracy: null })
    setFormError(null)
    setImageError(null)
    setSubmitted(null)
  }

  // ---------------------------------------------------------------- submit
  const canSubmit =
    !submitting &&
    location.state === 'granted' &&
    Boolean(location.lat !== null && location.lng !== null) &&
    Boolean(title.trim())

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (submitGuard.current) return
    setFormError(null)
    if (!title.trim()) {
      setFormError('Please enter a report title.')
      return
    }
    if (location.state !== 'granted') {
      setFormError('Location permission is required to submit a location-based report.')
      return
    }
    submitGuard.current = true
    setSubmitting(true)
    try {
      const report = await api.createCitizenReport({
        title: title.trim(),
        description: description.trim() || null,
        latitude: location.lat,
        longitude: location.lng,
        image: image.file ?? null,
      })
      setSubmitted(report)
    } catch (err) {
      console.error('Citizen report submission failed', err)
      setFormError(humanMessage(err))
    } finally {
      setSubmitting(false)
      submitGuard.current = false
    }
  }

  const coordLabel = useMemo(() => {
    if (location.lat === null || location.lng === null) return ''
    const lat = Math.abs(location.lat).toFixed(3)
    const lng = Math.abs(location.lng).toFixed(3)
    const latDir = location.lat >= 0 ? 'N' : 'S'
    const lngDir = location.lng >= 0 ? 'E' : 'W'
    return `${lat}° ${latDir}, ${lng}° ${lngDir}`
  }, [location.lat, location.lng])

  // ------------------------------------------------ success confirmation
  if (submitted) {
    return (
      <div className="citizen-fire-report flex min-h-screen w-full flex-col items-center justify-center bg-forest-bg px-6 py-10 text-center text-forest-text">
        <div className="flex h-20 w-20 items-center justify-center rounded-full bg-forest-primary text-white text-4xl shadow-lg">
          ✓
        </div>
        <h1 className="mt-5 font-display text-2xl font-bold">REPORT RECEIVED</h1>
        <p className="mt-1 text-sm text-forest-muted">
          {DEMO ? 'Demo only: saved in this browser. Nobody was notified.' : 'Your report has been received for review.'}
        </p>

        <dl className="mt-6 w-full max-w-sm rounded-2xl border border-forest-border bg-white p-5 text-left shadow-sm">
          <div className="flex items-center justify-between">
            <dt className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Report ID</dt>
            <dd className="font-mono text-sm font-bold text-forest-text">{submitted.reportId}</dd>
          </div>
          <div className="mt-3 flex items-center justify-between">
            <dt className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Status</dt>
            <dd>
              <span className="inline-flex items-center gap-1 rounded-full bg-forest-soft px-2.5 py-0.5 font-mono text-xs font-bold text-forest-dark">
                {submitted.status ?? 'NEW'}
              </span>
            </dd>
          </div>
          {submitted.title && (
            <p className="mt-3 border-t border-forest-border/60 pt-3 text-sm text-forest-text">
              {submitted.title}
            </p>
          )}
        </dl>

        <button
          type="button"
          onClick={resetForm}
          className="mt-6 w-full max-w-sm rounded-xl bg-forest-primary px-5 py-4 text-center text-base font-bold text-white shadow-md transition-colors hover:bg-forest-dark active:bg-forest-dark"
        >
          Submit another report
        </button>
      </div>
    )
  }

  return (
    <form
      onSubmit={handleSubmit}
      noValidate
      className="citizen-fire-report mx-auto flex min-h-screen w-full max-w-md flex-col bg-forest-bg px-5 py-6 text-forest-text"
    >
      {/* Brand */}
      <div className="flex items-center gap-2.5">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-forest-primary text-xl text-white shadow-md">🌲</span>
        <div>
          <h1 className="font-display text-lg font-extrabold tracking-tight text-forest-text">FOREST WATCH</h1>
          <p className="text-[11px] font-medium text-forest-muted">Citizen Fire Reporting</p>
        </div>
      </div>

      {/* Hero */}
      <div className="mt-8 text-center">
        <p className="text-5xl" aria-hidden="true">🔥</p>
        <h2 className="mt-2 font-display text-3xl font-extrabold tracking-tight">REPORT FIRE</h2>
        <p className="mx-auto mt-1 text-sm text-forest-muted">Help report a suspected forest fire.</p>
      </div>

      {/* Location */}
      <div className="mt-7 rounded-2xl border border-forest-border bg-white p-4 shadow-sm">
        <p className="text-xs font-bold uppercase tracking-wide text-forest-muted">📍 Location</p>
        <p className="mt-0.5 text-xs text-forest-muted">We use your phone's location — no details are stored without your report.</p>

        {location.state === 'idle' && (
          <button
            type="button"
            onClick={requestLocation}
            className="mt-3 w-full rounded-xl bg-forest-primary px-4 py-4 text-base font-bold text-white shadow-sm transition-colors hover:bg-forest-dark active:bg-forest-dark"
          >
            Use my location
          </button>
        )}

        {location.state === 'getting' && (
          <div className="mt-3 flex items-center justify-center gap-2 rounded-xl border border-forest-border bg-forest-bg px-4 py-4 text-sm font-semibold text-forest-text">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-forest-primary border-t-transparent" />
            Getting location…
          </div>
        )}

        {location.state === 'granted' && (
          <div className="mt-3 rounded-xl border border-forest-primary/40 bg-forest-soft/40 p-3">
            <p className="flex items-center gap-2 text-sm font-bold text-forest-dark">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-forest-primary text-[11px] text-white">✓</span>
              Location detected
            </p>
            <p className="mt-1 font-mono text-sm text-forest-text">{coordLabel}</p>
            {location.accuracy != null && (
              <p className="mt-0.5 text-[11px] text-forest-muted">
                Accuracy ±{Math.round(location.accuracy)} m (approx)
              </p>
            )}
            <button
              type="button"
              onClick={requestLocation}
              className="mt-2 text-xs font-semibold text-forest-primary underline-offset-2 hover:underline"
            >
              Update location
            </button>
          </div>
        )}

        {location.state === 'denied' && (
          <div className="mt-3 rounded-xl border border-risk-critical/30 bg-risk-critical/5 p-3">
            <p className="text-sm font-semibold text-risk-critical">Location permission denied</p>
            <p className="mt-0.5 text-xs text-forest-muted">
              Location permission is required to submit a location-based report.
            </p>
            <button
              type="button"
              onClick={requestLocation}
              className="mt-2 text-xs font-semibold text-forest-primary underline-offset-2 hover:underline"
            >
              Try again
            </button>
          </div>
        )}

        {location.state === 'unavailable' && (
          <div className="mt-3 rounded-xl border border-forest-border bg-forest-bg p-3">
            <p className="text-sm font-semibold text-forest-text">Location unavailable</p>
            <p className="mt-0.5 text-xs text-forest-muted">
              We could not determine your location right now. Please try again.
            </p>
            <button
              type="button"
              onClick={requestLocation}
              className="mt-2 text-xs font-semibold text-forest-primary underline-offset-2 hover:underline"
            >
              Try again
            </button>
          </div>
        )}
      </div>

      {/* Title */}
      <label className="mt-6 block">
        <span className="text-xs font-bold uppercase tracking-wide text-forest-muted">Report title</span>
        <input
          type="text"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Smoke near forest"
          className="mt-1.5 w-full rounded-xl border border-forest-border bg-white px-4 py-3.5 text-base outline-none transition focus:border-forest-primary focus:ring-2 focus:ring-forest-primary/30"
        />
      </label>

      {/* Image */}
      <div className="mt-6">
        <p className="text-xs font-bold uppercase tracking-wide text-forest-muted">Fire image (optional)</p>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          onChange={onImagePicked}
          className="hidden"
          id="citizen-image-input"
        />

        {!image.file ? (
          <label
            htmlFor="citizen-image-input"
            className="mt-1.5 block cursor-pointer rounded-xl border-2 border-dashed border-forest-border bg-white px-4 py-8 text-center transition hover:border-forest-primary"
          >
            <span className="text-3xl" aria-hidden="true">📷</span>
            <span className="mt-1 block text-sm font-semibold text-forest-primary">Add image</span>
            <span className="mt-0.5 block text-[11px] text-forest-muted">JPG, PNG or WebP · up to 10 MB</span>
            <span className="mt-1 block text-[11px] text-forest-muted">No image provided</span>
          </label>
        ) : (
          <div className="mt-1.5 overflow-hidden rounded-xl border border-forest-border bg-white shadow-sm">
            <img src={image.previewUrl} alt="Fire report preview" className="max-h-64 w-full object-cover" />
            <div className="flex gap-2 p-3">
              <label
                htmlFor="citizen-image-input"
                className="flex-1 cursor-pointer rounded-lg bg-forest-bg px-3 py-2.5 text-center text-sm font-semibold text-forest-primary transition hover:bg-forest-soft"
              >
                Replace
              </label>
              <button
                type="button"
                onClick={removeImage}
                className="flex-1 rounded-lg border border-forest-border bg-white px-3 py-2.5 text-center text-sm font-semibold text-forest-text transition hover:bg-forest-bg"
              >
                Remove
              </button>
            </div>
          </div>
        )}
        {imageError && <p className="mt-1.5 text-xs font-semibold text-risk-critical">{imageError}</p>}
      </div>

      {/* Description */}
      <label className="mt-6 block">
        <span className="text-xs font-bold uppercase tracking-wide text-forest-muted">Description</span>
        <textarea
          value={description}
          maxLength={1000}
          rows={3}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="What are you seeing?"
          className="mt-1.5 w-full resize-none rounded-xl border border-forest-border bg-white px-4 py-3.5 text-base outline-none transition focus:border-forest-primary focus:ring-2 focus:ring-forest-primary/30"
        />
      </label>

      {formError && (
        <p className="mt-4 rounded-xl border border-risk-critical/30 bg-risk-critical/5 px-4 py-3 text-sm font-semibold text-risk-critical">
          {formError}
        </p>
      )}

      <button
        type="submit"
        disabled={!canSubmit}
        className={`mt-7 w-full rounded-xl px-5 py-4 text-center text-base font-bold shadow-md transition-colors ${
          canSubmit
            ? 'bg-forest-primary text-white hover:bg-forest-dark active:bg-forest-dark'
            : 'cursor-not-allowed bg-forest-border text-forest-muted'
        }`}
      >
        {submitting ? 'Submitting report…' : '🔥 Report Fire'}
      </button>

      <p className="mt-4 pb-4 text-center text-[11px] leading-relaxed text-forest-muted">
        {DEMO
          ? 'Demo only: nothing leaves your browser and nobody is notified. For a real fire, call your local emergency number.'
          : 'Your location and any image are sent only when you submit. No account is needed.'}
      </p>
    </form>
  )
}