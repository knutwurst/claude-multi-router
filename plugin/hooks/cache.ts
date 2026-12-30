import type { Body } from './route'

type Usage = { input_tokens?: number; cache_read_input_tokens?: number | null; cache_creation_input_tokens?: number | null }

const smallestChat = 4096
const expectedShare = 0.8
const totals = new Map<string, number>()

export function withoutBillingHeader(system: Body['system']): Body['system'] {
  return Array.isArray(system) ? system.filter(block => !String(block.text ?? '').startsWith('x-anthropic-billing-header')) : system
}

export function reloadedTokens(key: string, usage: Usage | undefined): number {
  if (!usage || typeof usage.input_tokens !== 'number') return 0
  const cached = usage.cache_read_input_tokens ?? 0
  const total = usage.input_tokens + cached + (usage.cache_creation_input_tokens ?? 0)
  const previous = totals.get(key)
  totals.delete(key)
  totals.set(key, total)
  if (totals.size > 200) totals.delete(totals.keys().next().value as string)
  return previous !== undefined && previous >= smallestChat && total >= previous && cached < expectedShare * previous ? previous - cached : 0
}
