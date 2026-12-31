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

export function canonicalModel(name: string): string { return name }

export function tagModels(text: string, _cloud: boolean): RouterModel[] {
  type Row = { id?: unknown; display_name?: unknown; reasoning_efforts?: unknown }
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
    return Object.assign({ name: item.id, isCloud: false, contextLength: 0, efforts: supportedEfforts(item.reasoning_efforts) },
      typeof item.display_name === 'string' ? { displayName: item.display_name } : {}) as RouterModel
  })
}
