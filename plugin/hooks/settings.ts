import type { EngineInterface } from 'claude-code'
import type { Favorite, Mode, Preferences, SavedPreferences, Thinking } from '../types'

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

function validEffort(value: unknown): Thinking | undefined {
  return ['low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent', 'off', 'on'].includes(value as string) ? value as Thinking : undefined
}

function validate(value: unknown): SavedPreferences {
  const p = value as SavedPreferences
  if (!p || typeof p.enabled !== 'boolean' || !['full', 'subagent'].includes(p.mode) ||
      !(p.model === null && !p.enabled || typeof p.model === 'string' && p.model.trim())) {
    throw new Error('Invalid Router selection for this chat.')
  }
  const effort = validEffort(p.fullEffort)
  return {enabled: p.enabled, mode: p.mode, model: p.model, ...(effort ? { fullEffort: effort } : {})}
}

export async function readPreferences($: EngineInterface, id: string, _knownEmpty = false) {
  const stored = await $.store.get(key(id))
  return stored === undefined ? undefined : validate(stored)
}

export async function pinChat($: EngineInterface, id: string, seed: SavedPreferences, endpoint: string) {
  const saved = await readPreferences($, id)
  // A used chat keeps the setting it started with, even if the last setting changes later.
  if (!saved) await $.store.set(key(id), seed).catch(() => undefined)
  return { preferences: saved ?? seed, endpoint }
}

export async function savePreferences($: EngineInterface, id: string, patch: Partial<Preferences>, seed: { preferences: SavedPreferences }) {
  const value = validate({ ...seed.preferences, ...patch })
  await $.store.set(key(id), value)
  // A failed write only costs the start setting of the next new chat.
  await $.store.set(startKey, value).catch(() => undefined)
  return value
}

// The last setting chosen in any chat. Only new chats start with it.
const startKey = 'last-setting-v1'

// Returns undefined while Claude Code still starts the session and cannot tell if the chat is new.
export async function startPreferences($: EngineInterface): Promise<SavedPreferences | undefined> {
  const messages = await $.session.messages().catch(() => undefined)
  if (!Array.isArray(messages)) return undefined
  // A chat with replies but no saved setting is older than this plugin and stays off.
  if (messages.some(row => row.role === 'assistant')) return initial
  try {
    const stored = await $.store.get(startKey)
    return stored === undefined ? initial : validate(stored)
  } catch { return initial }
}

// The last model and effort of each service. All chats share it, so it only fills in a service change.
const lastKey = (service: string) => 'last-choice-v1:' + encodeURIComponent(service)

export async function rememberChoice($: EngineInterface, service: string, preferences: SavedPreferences) {
  if (!service || !preferences.model) return
  await $.store.set(lastKey(service), { model: preferences.model, ...(preferences.fullEffort ? { effort: preferences.fullEffort } : {}) })
}

export async function lastChoice($: EngineInterface, service: string): Promise<{ model: string; effort?: Thinking } | undefined> {
  const saved = await $.store.get(lastKey(service)) as { model?: unknown; effort?: unknown } | undefined
  if (!saved || typeof saved.model !== 'string' || !saved.model) return undefined
  return { model: saved.model, effort: validEffort(saved.effort) }
}

// Favorites belong to all chats. Each one keeps the effort last used with it.
const favoritesKey = 'favorites-v1'

export async function readFavorites($: EngineInterface): Promise<Favorite[]> {
  const saved = await $.store.get(favoritesKey)
  if (!Array.isArray(saved)) return []
  return saved.filter(row => row && typeof row.model === 'string' && row.model).map(row => favorite(row.model, validEffort(row.effort)))
}

const favorite = (model: string, effort?: Thinking): Favorite => ({ model, ...(effort ? { effort } : {}) })

export async function toggleFavorite($: EngineInterface, model: string, effort?: Thinking) {
  const rows = await readFavorites($)
  await $.store.set(favoritesKey, rows.some(row => row.model === model) ? rows.filter(row => row.model !== model) : [...rows, favorite(model, effort)])
}

export async function updateFavorite($: EngineInterface, model: string, effort?: Thinking) {
  const rows = await readFavorites($)
  if (rows.some(row => row.model === model && row.effort !== effort))
    await $.store.set(favoritesKey, rows.map(row => row.model === model ? favorite(model, effort) : row))
}
