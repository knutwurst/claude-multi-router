import { withoutBillingHeader } from './cache'
import type { EngineInterface, HttpInit, HttpResponse } from 'claude-code'
import type { RouterModel, Thinking } from '../types'
import type { Body } from './route'
import { tagModels, supportedEfforts } from './catalog'

export type Connection = Readonly<{ base: string; key: string; provider: 'router' | 'ollama' }>

export class RouterRequestError extends Error {
  constructor(message: string, readonly response: HttpResponse) { super(message) }
}

export class RouterConnectionError extends Error {
  constructor(endpoint: string) {
    super(`Can't reach the selected service at ${new URL(endpoint).host}. Check that it is running.`)
  }
}

async function readSettings($: EngineInterface): Promise<{ port?: unknown; gateway_token?: unknown; ollama?: unknown; ollama_keep?: unknown; ollama_base?: unknown; catalog?: unknown }> {
  const directory = await $.env.get('CLAUDE_MULTI_ROUTER_HOME')
  const home = await $.env.get('HOME')
  if (!directory && !home?.startsWith('/')) throw new Error('The user home directory is unavailable.')
  return JSON.parse(await $.fs.read((directory || home + '/Library/Application Support/Claude Multi Router') + '/plugin.json'))
}

// Changes with the model list of the Router.
export async function catalogStamp($: EngineInterface): Promise<unknown> {
  return (await readSettings($).catch(() => undefined))?.catalog
}

export async function ollamaEnabled($: EngineInterface): Promise<boolean> {
  return (await readSettings($).catch(() => undefined))?.ollama !== false
}

async function keepAlive($: EngineInterface): Promise<string | number> {
  const minutes = (await readSettings($).catch(() => undefined))?.ollama_keep
  if (minutes === -1) return -1
  return `${typeof minutes === 'number' && Number.isInteger(minutes) && minutes > 0 ? minutes : 30}m`
}

export async function setLoaded($: EngineInterface, connection: Connection, model: string, loaded = true): Promise<HttpResponse> {
  return safeResponse(await $.http.fetch(`${connection.base}/api/generate`, {
    method: 'POST', redirect: 'manual', headers: headers(connection), timeoutMs: 600_000,
    body: JSON.stringify({ model, keep_alive: loaded ? await keepAlive($) : 0 }),
  }))
}

export type OllamaUsage = { model: string; error: boolean; duration_ms: number; input?: number; output?: number; cached?: number; cache?: 'new' | 'hit' | 'missed' }

export async function reportOllama($: EngineInterface, usage: OllamaUsage): Promise<void> {
  try {
    const router = await getConnection($, '')
    await $.http.fetch(`${router.base}/ollama/usage`, { method: 'POST', redirect: 'manual', headers: headers(router), timeoutMs: 2000, body: JSON.stringify(usage) })
  } catch {}
}

export async function switchLoaded($: EngineInterface, name: string, loaded: boolean): Promise<string> {
  const connection = await getConnection($, '', 'ollama-local:')
  const { models, connectionIssue } = await discoverModels($, connection)
  if (connectionIssue) throw new Error(connectionIssue)
  const installed = models.map(row => row.name.slice('ollama-local:'.length))
  const model = [name, `${name}:latest`].find(item => installed.includes(item))
  if (!model) throw new Error(`Choose an installed Ollama model: ${installed.join(', ') || 'none found'}.`)
  await setLoaded($, connection, model, loaded)
  return model
}

export async function getConnection($: EngineInterface, _endpoint: string, model?: string): Promise<Connection> {
  if (model?.startsWith('ollama-local:')) {
    const configured = (await readSettings($).catch(() => undefined))?.ollama_base
    if (configured !== undefined && (typeof configured !== 'string' || !/^http:\/\/(127[.]0[.]0[.]1|\[::1\]):[1-9][0-9]{0,4}$/.test(configured) || Number(configured.split(':').pop()) > 65535))
      throw new Error('Ollama address must use a loopback host and a valid port.')
    return Object.freeze({ base: configured ?? 'http://127.0.0.1:11434', key: '', provider: 'ollama' })
  }
  try {
    const { port, gateway_token: key } = await readSettings($)
    if (typeof port === 'number' && Number.isInteger(port) && port > 0 && port <= 65535 && typeof key === 'string' && /^[\x21-\x7e]{1,512}$/.test(key))
      return Object.freeze({ base: `http://127.0.0.1:${port}`, key, provider: 'router' })
  } catch {}
  throw new Error('Router connection is missing or invalid. Start the Claude Multi Router app.')
}

export function headers(connection: Connection): Record<string, string> {
  return connection.provider === 'ollama'
    ? { 'content-type': 'application/json' }
    : { 'content-type': 'application/json', authorization: `Bearer ${connection.key}` }
}

function safeResponse(response: HttpResponse): HttpResponse {
  if (response.status >= 300 && response.status < 400) throw new Error('The local Router returned a redirect. The request was stopped to protect its token.')
  if (!response.ok) throw new RouterRequestError(response.status === 401 || response.status === 403
    ? 'The local Router refused authentication. Check its gateway token.'
    : `The local Router request failed (HTTP ${response.status}).`, response)
  return response
}

export async function showModel($: EngineInterface, connection: Connection, name: string): Promise<RouterModel> {
  const discovery = await discoverModels($, connection)
  if (discovery.connectionIssue) throw new Error(discovery.connectionIssue)
  const model = discovery.models.find(row => row.name === name)
  if (!model) throw new Error(connection.provider === 'ollama' ? 'This model is not installed locally in Ollama.' : 'The Router does not list this model. Refresh the catalog or choose another model.')
  if (connection.provider === 'ollama') {
    const response = await $.http.fetch(connection.base + '/api/show', {
      method: 'POST', headers: headers(connection), redirect: 'manual',
      body: JSON.stringify({ model: name.slice('ollama-local:'.length) }),
    })
    if (!response.ok) throw new Error('Cannot verify the local Ollama model.')
    const info = JSON.parse(response.text)
    if (info.remote_host || info.remote_model) throw new Error('Choose a local Ollama model.')
    model.efforts = supportedEfforts(info.thinking?.values)
  }
  return model
}

export async function probe($: EngineInterface, connection: Connection) {
  const isOllama = connection.provider === 'ollama'
  const response = await $.http.fetch(connection.base + (isOllama ? '/api/tags' : '/health'), { headers: headers(connection), redirect: 'manual' })
  return response.ok && (isOllama || response.text === 'OK')
}

export type Discovery = { models: RouterModel[]; complete: boolean; connectionIssue?: string }

export async function discoverModels($: EngineInterface, connection: Connection): Promise<Discovery> {
  if (connection.provider === 'ollama') {
    if (!await ollamaEnabled($)) return { models: [], complete: true, connectionIssue: 'Ollama is turned off in the Claude Multi Router app.' }
    return discoverOllamaModels($, connection)
  }
  try {
    const health = safeResponse(await $.http.fetch(connection.base + '/health', { headers: headers(connection), redirect: 'manual' }))
    if (health.text !== 'OK') throw new Error('Invalid Router response.')
    const response = safeResponse(await $.http.fetch(`${connection.base}/all/v1/models`, {
      headers: headers(connection), redirect: 'manual',
    }))
    const models = tagModels(response.text, false)
    return { models, complete: true }
  } catch (error) {
    const message = error instanceof RouterRequestError ? error.message : 'Router is unreachable or the model list is invalid. Check the Router app.'
    return { models: [], complete: false, connectionIssue: message }
  }
}

export async function discoverOllamaModels($: EngineInterface, connection: Connection): Promise<Discovery> {
  try {
    const response = safeResponse(await $.http.fetch(`${connection.base}/api/tags`, {
      headers: headers(connection), redirect: 'manual',
    }))
    const parsed = JSON.parse(response.text) as { models?: unknown }
    if (!parsed || !Array.isArray(parsed.models)) throw new Error('Invalid Ollama response.')
    const models = parsed.models.flatMap(row => {
      if (!row || typeof row !== 'object' || typeof (row as { name?: unknown }).name !== 'string' || !(row as { name: string }).name.trim())
        throw new Error('Invalid Ollama response.')
      const name = (row as { name: string }).name
      if ('remote_host' in row && row.remote_host || 'remote_model' in row && row.remote_model || /[:-]cloud$/i.test(name)) return []
      return { name: `ollama-local:${name}`, displayName: `Ollama · ${name}`, isCloud: false, contextLength: 0, efforts: [] } as RouterModel
    })
    return { models, complete: true }
  } catch {
    return { models: [], complete: false, connectionIssue: 'Ollama is unreachable or its model list is invalid.' }
  }
}

export async function prepareRequest(
  _engine: EngineInterface,
  body: Body,
  model: string,
  effort: Thinking | 'least' | undefined,
  connection: Connection,
  known?: RouterModel,
): Promise<{ url: string; init: HttpInit; capabilities: RouterModel }> {
  if (!model.trim()) throw new Error('Choose a Router model.')
  const isOllama = model.startsWith('ollama-local:')
  if ((isOllama && connection.provider !== 'ollama') || (!isOllama && connection.provider !== 'router'))
    throw new Error('The selected model does not match the connected provider.')
  const target = isOllama ? model.slice('ollama-local:'.length) : model
  if (!target.trim()) throw new Error('Choose a model.')
  const capabilities = known?.name === model ? known : await showModel(_engine, connection, model)
  const selected = effort === 'least' ? undefined : effort
  if (selected && !capabilities.efforts.includes(selected)) {
    throw new Error('This reasoning effort is unavailable. Use /router effort default.')
  }
  const override = isOllama && selected ? {
    thinking: { type: selected === 'off' ? 'disabled' : 'enabled' },
    output_config: { ...body.output_config, effort: ['on', 'off'].includes(selected) ? undefined : selected },
  } : {}
  return {
    url: connection.base + (isOllama ? '/v1/messages' : '/all/v1/messages'), capabilities,
    init: {
      method: 'POST', redirect: 'manual',
      headers: { ...headers(connection), 'anthropic-version': '2023-06-01' },
      body: JSON.stringify({ ...body, ...override, system: isOllama ? withoutBillingHeader(body.system) : body.system, router_effort: isOllama ? undefined : selected, model: target, metadata: undefined, diagnostics: undefined, fallbacks: undefined, thread: undefined }),
    },
  }
}
