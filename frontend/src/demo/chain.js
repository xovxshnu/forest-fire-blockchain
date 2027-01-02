// The backend's hash-linked ledger (app/ml/chain_utils.py and
// BlockchainService.verify_chain) with real SHA-256 from the Web Crypto API.
// Blocks keep the backend's stored (snake_case) shape so hashes match exactly.

const NOT_HASHED = [
  'current_hash', 'ethereum_tx_hash', 'ethereum_block_number', 'ethereum_chain_id',
  'ethereum_status', 'ethereum_error_message',
]

// json.dumps(data, sort_keys=True, separators=(",", ":"))
export function canonicalJson(block) {
  const entries = Object.keys(block)
    .filter((key) => !NOT_HASHED.includes(key))
    .sort()
    .map((key) => {
      const value = block[key]
      // Python writes the float 1.0 as "1.0"; JavaScript would write "1".
      const text = key === 'fire_probability' && Number.isInteger(value)
        ? value.toFixed(1)
        : JSON.stringify(value)
      return `${JSON.stringify(key)}:${text}`
    })
  return `{${entries.join(',')}}`.replace(
    /[\u007f-\uffff]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`,
  )
}

export async function hashBlock(block) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(canonicalJson(block)))
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

export async function verifyChain(blocks) {
  const chain = [...blocks].sort((a, b) => a.index - b.index)
  const fail = (i, reason) => ({ valid: false, blocks_checked: i + 1, invalid_block: i, reason })
  for (let i = 0; i < chain.length; i += 1) {
    const block = chain[i]
    if (block.index !== i) return fail(i, 'INVALID_INDEX_SEQUENCE')
    if (i === 0 && (block.event_type !== 'GENESIS' || block.previous_hash !== '0'.repeat(64))) {
      return fail(0, 'INVALID_GENESIS')
    }
    if ((await hashBlock(block)) !== block.current_hash) return fail(i, 'HASH_MISMATCH')
    if (i > 0 && block.previous_hash !== chain[i - 1].current_hash) return fail(i, 'PREVIOUS_HASH_MISMATCH')
  }
  // Snake-case keys, as the real /blockchain/verify returns them.
  return { valid: true, blocks_checked: chain.length, invalid_block: null, reason: null }
}
