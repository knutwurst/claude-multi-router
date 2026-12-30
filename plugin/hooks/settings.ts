import type { EngineInterface } from 'claude-code'
import type { Mode, Preferences, SavedPreferences } from '../types'

const modeDefaults: Record<Mode, string> = { subagent: '', full: '' }

export const initial: SavedPreferences = { enabled: false, mode: 'full', model: null }

export function modelForMode(p: SavedPreferences, mode = p.mode) {
  return p.model ?? modeDefaults[mode]
}

export function route(p: SavedPreferences) {
  const mode = p.enabled ? p.mode : 'off'
  const model = modelForMode(p)
  return { mode, model, main: mode === 'full' ? model : '', worker: p.enabled ? model : '' } as const
}

export async function defaultEndpoint(_$: EngineInterface) { return 'http://127.0.0.1:17843' }
export async function readEndpoint($: EngineInterface, _id: string) { return defaultEndpoint($) }

function key(id: string) {
  if (!id) throw new Error('Chat ID is missing.')
  return 'route:' + encodeURIComponent(id)
}

function validate(value: unknown): SavedPreferences {
  const p = value as SavedPreferences
  if (!p || typeof p.enabled !== 'boolean' || !['full', 'subagent'].includes(p.mode) ||
      !(p.model === null && !p.enabled || typeof p.model === 'string' && p.model.trim())) {
    throw new Error('Invalid Router selection for this chat.')
  }
  const effort = ['low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent', 'off', 'on'].includes(p.fullEffort ?? '') ? p.fullEffort : undefined
  return {enabled: p.enabled, mode: p.mode, model: p.model, ...(effort ? { fullEffort: effort } : {})}
}

export async function readPreferences($: EngineInterface, id: string, _knownEmpty = false) {
  const stored = await $.store.get(key(id))
  return stored === undefined ? undefined : validate(stored)
}

export async function pinChat($: EngineInterface, id: string, seed: SavedPreferences, endpoint: string) {
  return { preferences: await readPreferences($, id) ?? seed, endpoint }
}

export async function savePreferences($: EngineInterface, id: string, patch: Partial<Preferences>, seed: { preferences: SavedPreferences }) {
  const value = validate({ ...seed.preferences, ...patch })
  await $.store.set(key(id), value)
  return value
}
