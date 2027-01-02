// Demo state: starts from the recording, kept in this browser's localStorage.
// Nothing here is ever sent anywhere.
import recorded from './data/recorded.json'
import { hashBlock } from './chain.js'

const KEY = 'ff-demo-state-v1'

const initial = () => ({
  blocks: structuredClone(recorded.blocks),
  alerts: structuredClone(recorded.alerts),
  monitoring: {},
  reports: [],
  sampleStatus: recorded.report.status,
  tampered: null,
})

let memory = null

export function load() {
  if (memory) return memory
  try {
    memory = JSON.parse(localStorage.getItem(KEY))
  } catch {
    // unreadable or blocked storage: fall back to a fresh copy
  }
  memory = memory || initial()
  return memory
}

export function save() {
  try {
    localStorage.setItem(KEY, JSON.stringify(memory))
  } catch {
    // storage full or blocked: the state still lives in memory
  }
}

export function reset() {
  memory = initial()
  save()
}

let queue = Promise.resolve()

// Append one at a time so two quick predictions cannot fork the chain.
export function appendBlock(event) {
  const run = queue.then(async () => {
    const state = load()
    const last = state.blocks.reduce((a, b) => (b.index > a.index ? b : a))
    const block = {
      id: crypto.randomUUID(),
      timestamp: new Date().toISOString(),
      zone_id: event.zoneId,
      zone_name: event.zoneName,
      action: event.action,
      status: 'COMPLETED',
      index: last.index + 1,
      event_type: 'AI_PREDICTION',
      fire_probability: event.fireProbability,
      risk_level: event.riskLevel,
      previous_hash: last.current_hash,
    }
    block.current_hash = await hashBlock(block)
    state.blocks.push(block)
    save()
    return block
  })
  queue = run.catch(() => {})
  return run
}

export function isTampered() {
  return Boolean(load().tampered)
}

// Edit a stored block without re-hashing it, as an attacker with database
// access would. Verification must then fail.
export function tamper() {
  const state = load()
  const block = state.blocks.find((b) => b.index === 1)
  if (!block || state.tampered) return
  state.tampered = { fire_probability: block.fire_probability, risk_level: block.risk_level }
  block.fire_probability = 0.05
  block.risk_level = 'LOW'
  save()
}

export function restore() {
  const state = load()
  const block = state.blocks.find((b) => b.index === 1)
  if (!block || !state.tampered) return
  Object.assign(block, state.tampered)
  state.tampered = null
  save()
}
