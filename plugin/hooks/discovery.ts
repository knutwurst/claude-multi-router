import type { EngineInterface } from 'claude-code'
import { showModel, discoverModels, getConnection, probe, type Discovery } from './gateway'

async function source($: EngineInterface, model?: string): Promise<Discovery> {
  try {
    return await discoverModels($, await getConnection($, '', model))
  } catch {
    return { models: [], complete: false, connectionIssue: 'Check the Router app and its connection file.' }
  }
}

export async function isReachable($: EngineInterface, model = '') {
  try { return await probe($, await getConnection($, '', model)) }
  catch { return false }
}

export async function loadCatalog($: EngineInterface, selected = ''): Promise<Discovery> {
  const [router, local] = await Promise.all([source($), source($, 'ollama-local:')])
  // The Router sends its models in the order of the cards in the app. Ollama goes to the place of its card.
  const models = [...router.models.filter(row => !row.afterOllama), ...local.models, ...router.models.filter(row => row.afterOllama)]
  const current = models.find(row => row.name === selected)
  if (current && selected.startsWith('ollama-local:')) {
    const connection = await getConnection($, '', selected)
    current.efforts = (await showModel($, connection, selected)).efforts
  }
  const active = selected.startsWith('ollama-local:') ? local : router
  const connectionIssue = !models.length
    ? [router.connectionIssue, local.connectionIssue].filter(Boolean).join(' ') || 'No models available.'
    : selected && !models.some(row => row.name === selected)
      ? active.connectionIssue || 'The selected model is no longer available.' : undefined
  return { models, complete: active.complete && !active.connectionIssue, connectionIssue }
}
