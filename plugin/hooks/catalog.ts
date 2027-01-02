import type { RouterModel, Thinking } from '../types'

export function supportedEfforts(values: unknown): Thinking[] {
  if (!Array.isArray(values)) return []
  const allowed: Thinking[] = ['off', 'on', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent']
  return allowed.filter(level => values.includes(level) ||
    (level === 'off' && values.includes(false)) || (level === 'on' && values.includes(true)))
}

export function displayName(model: string): string {
  return model || 'Claude'
}

export function serviceOf(label: string) {
  const split = label.lastIndexOf(' · ')
  return split < 0 ? { service: 'Other', short: label } : { service: label.slice(0, split), short: label.slice(split + 3) }
}

function size(tokens: number): string {
  return tokens >= 1e6 ? `${Math.floor(tokens / 1e5) / 10}M` : `${Math.floor(tokens / 1000)}K`
}

export function modelNote(model: RouterModel): string {
  return [model.free ? 'free' : '', model.vision === undefined ? '' : model.vision ? 'reads images' : 'no images', model.requestCap ? `up to ${size(model.requestCap)} per request` : '',
    model.contextLength ? `${size(model.contextLength)} context` : ''].filter(Boolean).join(', ')
}

function count(value: unknown): number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : 0
}

export function canonicalModel(name: string): string { return name }

export function tagModels(text: string, _cloud: boolean): RouterModel[] {
  type Row = { id?: unknown; display_name?: unknown; reasoning_efforts?: unknown; free?: unknown; request_cap?: unknown; context?: unknown; vision?: unknown; after_ollama?: unknown }
  const parsed = JSON.parse(text) as { data?: unknown }
  if (!parsed || !Array.isArray(parsed.data)) {
    throw new Error('The local Router returned an invalid model list.')
  }
  return parsed.data.map(row => {
    if (!row || typeof row !== 'object') throw new Error('The local Router returned an invalid model list.')
    const item = row as Row
    if (typeof item.id !== 'string' || !item.id.trim() || item.id.startsWith('ollama-local:') ||
        (item.display_name !== undefined && typeof item.display_name !== 'string')) {
      throw new Error('The local Router returned an invalid model list.')
    }
    return Object.assign({ name: item.id, isCloud: false, contextLength: count(item.context), efforts: supportedEfforts(item.reasoning_efforts) },
      item.free === true ? { free: true } : {}, item.after_ollama === true ? { afterOllama: true } : {}, typeof item.vision === 'boolean' ? { vision: item.vision } : {}, count(item.request_cap) ? { requestCap: count(item.request_cap) } : {},
      typeof item.display_name === 'string' ? { displayName: item.display_name } : {}) as RouterModel
  })
}
