import type { EngineInterface } from 'claude-code'
import { getConnection } from './gateway'
import { getChat } from './runtime'

export function isClaudeModel(model?: string): boolean {
  return !!model && /^claude-[\w.-]+(?:\[1m\])?$/i.test(model)
}

export async function allowNativeModel($: EngineInterface, url: string, model: string): Promise<boolean> {
  if (isClaudeModel(model)) return true
  const base = await $.env.get('ANTHROPIC_BASE_URL')
  if (!base) return false
  const target = new URL(url)
  if (target.origin !== new URL(base).origin || /(^|\.)anthropic\.com\.?$/i.test(target.hostname)) return false
  const gateway = await getConnection($, '').catch(() => undefined)
  if (gateway && target.origin === gateway.base && target.pathname.startsWith('/all/')) return true
  return !await isRouterModel($, model)
}

async function isRouterModel($: EngineInterface, candidate: string): Promise<boolean> {
  const view = await getChat($, 'cached')
  if (candidate === view.route.model) return true
  if (view.models.some(model => candidate === model.name)) return true
  return false
}
