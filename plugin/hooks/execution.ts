import type { EngineInterface, Hook, HttpResponse } from 'claude-code'
import type { Mode, RouterModel, Thinking, WorkerRoute } from '../types'
import { route } from './settings'
import { getChat, updateView } from './runtime'
import { getConnection, prepareRequest, RouterConnectionError, RouterRequestError, reportOllama, setLoaded } from './gateway'
import type { Connection } from './gateway'
import { reloadedTokens } from './cache'
import { matchingReply, type Body, toolResultsMatch, withoutUnsignedThinking } from './route'
import { allowNativeModel, isClaudeModel } from './models'

import type { WebFetchInput } from './webfetch'

type Fetch = Parameters<Hook<'http.fetch'>>

type HistoryEntry = {
  request: Body
  router: boolean
  turnId?: string
  rows?: Parameters<typeof matchingReply>[0]
  replyUuid?: string
}
type Run = {
  sessionId: string
  connection?: Connection
  model: string
  effort?: Thinking
  stepModel: string
  resolvedModel?: string
  failure?: string
  noticeRevision?: number
  previousConnectionIssue?: string
  worker?: boolean
  previousWorker?: WorkerRoute
  routerThread?: boolean
  mode?: Mode | 'off'
  request?: 'pending' | 'accepted'
  sent?: Body['messages']
  requestId?: string
  routing?: 'confirmed' | 'missed'
  previousWarningTurn?: string
  retired?: boolean
  workflow?: boolean
  forked?: boolean
  turnId?: string
  modelInfo?: RouterModel | Error
  precompute?: boolean
}
const turns = new Map<string, Run>()
const agents = new Map<string, Run>()
const inFlight = new Map<string, Run>()
const compactions = new Map<string, Run>()
const history = new Map<string, HistoryEntry>()
let noticeRevision = 0
const MAIN = 'main'
const BLOCKED = 'Router full mode blocks background requests to Claude.'
const UNKNOWN_ROUTE = 'Could not confirm the Router settings for this chat. Check the settings and retry.'
const OUTSIDE_STEP = 'Cannot verify this model outside an active inference step. Choose a Claude model with /model.'
const CHOOSE_NATIVE = 'Choose a Claude model with /model for native requests.'
const INVALID_CONNECTION = 'Router connection is missing. Check the Router app and plugin.json.'
const PARTIAL_REQUEST = 'Claude Code sent only part of this conversation.'

async function updateWorker($: EngineInterface, agentId: string, turnId: string, run?: Run) {
  await updateView($, state => {
    const workers = state.workers ?? []
    if (run) {
      if (!run.connection || run.retired || run.failure || run.turnId !== turnId || state.owner !== run.sessionId) return state
      const worker = { agentId, turnId, model: run.model, endpoint: run.connection.base }
      return { ...state, workers: [...workers.filter(w => w.agentId !== agentId), worker] }
    }
    const remaining = workers.filter(w => w.agentId !== agentId || w.turnId !== turnId)
    return remaining.length === workers.length ? state : { ...state, workers: remaining }
  }).catch(() => undefined)
}

function label(model: string): string {
  return model.replace(/[\x00-\x1f\x7f]/g, '').slice(0, 200)
}

const CACHE_IGNORED = 'Stopped to protect your limit: the service ignored the cache twice in a row and charged the chat again. Send your message again to continue anyway.'

async function fail($: EngineInterface, run: Run, phase: string, reason: string, response?: HttpResponse) {
  const status = response?.status
  const firstFailure = !run.failure
  const detail = header(response?.headers, 'x-router-message') ||
    (status === 429 ? 'Rate limit reached. Try again later or choose another model.'
    : status === 401 || status === 403 ? 'Router authorization failed. Check sign-in.'
    : status === 404 && phase === 'preparation' ? 'Router could not find this model. Check the model in Settings.'
    : status === 422 ? CACHE_IGNORED
    : status === 413 ? 'The request is too large. Shorten the conversation and try again.'
    : status !== undefined && status >= 500 ? 'Router is unavailable. Try again later.'
    : phase === 'history' && !run.worker && reason === PARTIAL_REQUEST ? `${reason} Retry this message. If it happens again, start a new conversation.`
    : phase === 'history' ? `${reason} ${run.workflow ? 'Rerun the workflow.' : run.worker ? 'Rerun this subagent.' : 'Start a new conversation.'}`
    : reason)
  run.failure = phase === 'connection' || status === 422 ? detail
    : phase === 'history' ? `Router history failed: ${detail}`
    : `Router ${phase} failed${status ? ` (HTTP ${status})` : ''}: ${detail} Choose a model with /router model, then start a new turn.`
  const model = label(run.model)
  if (firstFailure) {
    try {
      if (run.sessionId === await $.session.id()) {
        const role = run.worker ? 'subagent' : 'request'
        $.ui.log(`Router ${role} failed (${model}${status ? `, HTTP ${status}` : ''}). ${detail}`, { to: 'transcript' })
      }
    } catch {}
  }
  return { deny: run.failure }
}

function historyKey(sessionId: string, loop: string): string {
  return JSON.stringify([sessionId, loop])
}

async function releaseRun($: EngineInterface, run: Run, agentId?: string) {
  if (agentId && run.turnId) {
    history.delete(historyKey(run.sessionId, agentId))
    await updateWorker($, agentId, run.turnId)
  }
}

const switched = new Map<string, string>()

function announceSwitch($: EngineInterface, run: Run, response: HttpResponse): void {
  const provider = header(response.headers, 'x-router-provider')
  const account = header(response.headers, 'x-router-account')
  const target = [provider && `${header(response.headers, 'x-router-model')} (${provider})`, account && `account ${account}`].filter(Boolean).join(', ')
  if (!target || switched.get(run.sessionId) === target) return
  switched.set(run.sessionId, target)
  try { $.ui.log(`Router failover: this chat continues with ${target}.`, { to: 'transcript' }) } catch {}
}

export function forgetChat(sessionId: string): void {
  history.delete(historyKey(sessionId, MAIN))
  switched.delete(sessionId)
  for (const [turnId, run] of turns) {
    if (run.sessionId !== sessionId) continue
    run.retired = true
    turns.delete(turnId)
  }
}

function templateOnly({ system, tools }: Body, router = false): HistoryEntry {
  return { request: { system, tools }, router }
}

function continuationTemplate(body: Body, before?: Body): Body | undefined {
  const hasPrompt = typeof body.system === 'string' ? body.system.trim()
    : body.system?.some(block => block.text?.trim() && !block.text.startsWith('x-anthropic-billing-header:'))
  if (!before && (!hasPrompt || !Array.isArray(body.tools))) return
  return { system: hasPrompt ? body.system : before?.system, tools: body.tools ?? before?.tools }
}

async function remember($: EngineInterface, run: Run, loop: string, body: Body): Promise<void> {
  if (run.retired) return
  const key = historyKey(run.sessionId, loop)
  const router = Boolean(run.model)
  if (router) history.set(key, { request: body, router, turnId: run.turnId, rows: [] })
  else {
    const template = body.thread?.type === 'continue' ? continuationTemplate(body, history.get(key)?.request) : body
    if (template) history.set(key, templateOnly(template))
  }
  if (loop !== MAIN || router === Boolean(run.routerThread)) return
  run.routerThread = router
  await updateView($, state => state.owner === run.sessionId && !run.retired
    ? { ...state, routerThread: router } : state).catch(() => undefined)
}

async function continuesRememberedReply($: EngineInterface, entry: HistoryEntry): Promise<boolean> {
  if (!entry.replyUuid) return false
  const following = await $.session.messages({ after: entry.replyUuid }).catch(() => undefined)
  return Array.isArray(following) && following.length < 4096 && following.every(row => row.role === 'user')
}

async function snapshot($: EngineInterface, stepModel: string, worker: boolean, agentId?: string): Promise<Run> {
  const sessionId = await $.session.id()
  const view = await getChat($, 'pin').catch(() => undefined)
  if (view?.owner !== sessionId) {
    return { sessionId, stepModel, worker, model: '', failure: UNKNOWN_ROUTE }
  }
  const { mode, main, worker: workerModel } = view.route
  const model = worker ? workerModel : main
  const effort = view.preferences.fullEffort
  const run: Run = {
    sessionId, stepModel, model, effort, worker, mode,
    routerThread: !worker && (history.get(historyKey(sessionId, MAIN))?.router ?? view.routerThread),
    previousWorker: agentId ? view.workers?.find(w => w.agentId === agentId) : undefined,
    previousConnectionIssue: view.connectionIssue,
    previousWarningTurn: view.routingWarning?.turnId, noticeRevision,
  }
  if (model) {
    try {
      const connection = await getConnection($, view.endpoint, model)
      if (sessionId !== await $.session.id()) throw new Error('Chat changed while capturing the connection.')
      run.connection = connection
    }
    catch { await fail($, run, 'connection', INVALID_CONNECTION) }
  }
  return run
}

export async function executionSpawn($: EngineInterface, e: Parameters<Hook<'agent.spawn'>>[1], next: Parameters<Hook<'agent.spawn'>>[2]) {
  if (e.resume && agents.has(e.resume.agentId)) return next(e)
  const run = await snapshot($, e.model ?? e.parentModel, true, e.resume?.agentId)
  const started = await next(e)
  if (started.agentId && !agents.has(started.agentId)) {
    run.workflow = Boolean(e.workflow)
    run.resolvedModel = started.model
    agents.set(started.agentId, run)
  }
  return started
}

export const recordResponse: Hook<'session.append'> = async ($, e, next) => {
  if (e.message.role !== 'assistant' || (!e.agentId && !turns.size)) return next(e)
  const worker = e.agentId ? agents.get(e.agentId) : undefined
  const owner = e.agentId ? worker?.sessionId : await $.session.id().catch(() => undefined)
  const entry = owner && history.get(historyKey(owner, e.agentId ?? MAIN))
  if (!entry || !entry.rows || !entry.turnId) return next(e)
  const run = worker ?? turns.get(entry.turnId)
  if (run?.request !== 'accepted' || run.turnId !== entry.turnId) return next(e)

  const rows = entry.rows
  const index = rows.length
  rows.push(undefined)
  const result = await next(e)
  if (entry.rows === rows && result.message?.role === 'assistant') {
    rows[index] = result.message.content
    if (index === rows.length - 1) entry.replyUuid = result.uuid
  }
  return result
}

export async function* executionStep($: EngineInterface, e: Parameters<Hook<'turn.step'>>[1], next: Parameters<Hook<'turn.step'>>[2]) {
  const loop = e.agentId ?? MAIN
  const runs = e.agentId ? agents : turns
  const id = e.agentId ?? e.turnId
  let run = runs.get(id)
  if (!run || run.turnId && run.turnId !== e.turnId) {
    if (!e.agentId) noticeRevision++
    const fresh = await snapshot($, e.model, !!e.agentId, e.agentId)
    const existing = runs.get(id)
    if (existing && existing !== run) {
      run = existing
    } else {
      fresh.forked = run ? run.forked : !!e.agentId
      fresh.workflow = run?.workflow
      fresh.resolvedModel = run?.resolvedModel
      fresh.turnId = e.turnId
      runs.set(id, fresh)
      if (existing) {
        existing.retired = true
        await releaseRun($, existing, e.agentId)
      }
      run = fresh
    }
  }
  if (run.previousWorker?.turnId !== e.turnId) run.previousWorker = undefined
  run.turnId ??= e.turnId
  run.stepModel = e.model
  if (e.model === 'default' && !run.worker) run.resolvedModel = await $.session.model().catch(() => undefined)
  run.request = undefined
  run.sent = undefined
  run.requestId = undefined
  inFlight.set(loop, run)
  const started = Date.now()
  let reported = false
  try {
    const result = yield* next(e)
    if (result.stopReason && !next.signal?.aborted) run.routing ??= 'missed'
    const connection = run.connection
    if (run.request === 'accepted' && connection?.provider === 'ollama' && result.usage && !next.signal?.aborted) {
      const model = run.model.slice('ollama-local:'.length)
      const reloaded = reloadedTokens(JSON.stringify([run.sessionId, loop, model]), result.usage)
      if (reloaded) $.ui.log(`Ollama did not reuse its cache and read ${reloaded.toLocaleString('en-US')} tokens again (${model}).`, { to: 'transcript' })
      const { input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens } = result.usage
      const cached = cache_read_input_tokens ?? 0
      reported = true
      await Promise.all([setLoaded($, connection, model).catch(() => undefined), reportOllama($, {
        model, error: false, duration_ms: Date.now() - started, input: input_tokens + cached + (cache_creation_input_tokens ?? 0),
        output: output_tokens, cached, cache: reloaded ? 'missed' : cached ? 'hit' : 'new',
      })])
    }
    return result
  } catch (error) {
    if (run.request === 'accepted' && !run.failure && !next.signal?.aborted) await fail($, run, 'stream', 'The response was interrupted before it finished.')
    throw error
  } finally {
    if (!reported && run.failure && run.connection?.provider === 'ollama' && !next.signal?.aborted)
      await reportOllama($, { model: run.model.slice('ollama-local:'.length), error: true, duration_ms: Date.now() - started })
    run.sent = undefined
    if (inFlight.get(loop) === run) inFlight.delete(loop)
    if (e.agentId && (run.failure || next.signal?.aborted)) await updateWorker($, e.agentId, e.turnId)
  }
}

export async function executionCompact($: EngineInterface, e: Parameters<Hook<'session.compact'>>[1], next: Parameters<Hook<'session.compact'>>[2]) {
  const loop = e.agentId ?? MAIN
  const active = compactions.get(loop)
  // The real compaction takes over, so the end of a precompute does not remove its entry.
  if (active && (!active.precompute || e.trigger === 'precompute')) return next(e)
  const owner = e.agentId ? agents.get(e.agentId) : inFlight.get(loop)
  if (e.agentId && !owner) return next(e)
  const run: Run = owner ? { ...owner, request: undefined } : await snapshot($, await $.session.model(), false)
  run.precompute = e.trigger === 'precompute'
  compactions.set(loop, run)
  const key = historyKey(run.sessionId, loop)
  const previous = history.get(key)
  try {
    const result = await next(e)
    if (e.trigger !== 'precompute' && result.messages && previous && history.get(key) === previous) {
      history.set(key, templateOnly(previous.request, previous.router))
    }
    return result
  } finally {
    if (compactions.get(loop) === run) compactions.delete(loop)
  }
}

async function updateRoutingWarning($: EngineInterface, run: Run, current: () => boolean) {
  const { turnId, model, routing, previousWarningTurn } = run
  if (!model || !turnId || run.failure || !routing || (routing === 'confirmed' && !previousWarningTurn)) return
  await updateView($, state => {
    const selected = route(state.preferences)
    if (!current() || state.owner !== run.sessionId || noticeRevision !== run.noticeRevision ||
        (run.worker ? selected.worker : selected.main) !== model) return state
    if (routing === 'confirmed' && state.routingWarning?.turnId !== previousWarningTurn) return state
    const routingWarning = routing === 'missed' ? { turnId, model, worker: Boolean(run.worker) } : undefined
    return { ...state, routingWarning }
  }).catch(() => undefined)
}

export async function executionComplete($: EngineInterface, e: Parameters<Hook<'turn.complete'>>[1], next: Parameters<Hook<'turn.complete'>>[2]) {
  const agent = e.agentId
  const runs = agent ? agents : turns
  const id = agent ?? e.turnId
  const run = runs.get(id)
  if (!run) {
    if (agent) await updateWorker($, agent, e.turnId)
    return next(e)
  }
  run.turnId ??= e.turnId
  if (run.turnId !== e.turnId) return next(e)
  const current = () => run.turnId === e.turnId && runs.get(id) === run
  let completed = false
  try {
    if (run.model && !run.failure && !e.isAborted) {
      if (e.reason === 'error') await fail($, run, 'response', 'Claude Code reported an API error before the answer finished.')
      if (e.reason === 'refusal') await fail($, run, 'refusal', 'The model declined the request.')
    }
    const result = await next(e)
    completed = true
    if (e.reason === 'answer' && !e.isAborted && current()) await updateRoutingWarning($, run, current)
    return result
  } finally {
    if (current()) {
      run.retired = true
      runs.delete(id)
      const loop = agent ?? MAIN
      if (inFlight.get(loop) === run) inFlight.delete(loop)
      const key = historyKey(run.sessionId, MAIN)
      const entry = agent ? undefined : history.get(key)
      if (entry?.turnId === e.turnId) {
        entry.rows = undefined
        entry.turnId = undefined
        if (!completed || e.reason !== 'answer' || e.isAborted || run.request !== 'accepted' || run.failure) {
          history.set(key, templateOnly(entry.request, entry.router))
        } else if (!entry.replyUuid) {
          const rows = await $.session.messages({ last: 1 }).catch(() => undefined)
          const reply = Array.isArray(rows) ? rows.at(-1) : undefined
          if (reply?.role === 'assistant') entry.replyUuid = reply.uuid
        }
      }
      await releaseRun($, run, agent)
    }
  }
}

function header(headers: Record<string, string> | undefined, name: string): string {
  return Object.entries(headers ?? {}).find(([key]) => key.toLowerCase() === name)?.[1] ?? ''
}

function forkedLoop(): string {
  const loops = [...inFlight].filter(([loop, run]) => loop !== MAIN && run.forked).map(([loop]) => loop)
  return loops.length === 1 ? loops[0]! : ''
}

function matchesStepModel(model: string | undefined, step: string): boolean {
  if (!model) return false
  return step === 'default' || model.replace(/\[1m\]$/i, '') === step.replace(/\[1m\]$/i, '')
}

function workerRouteChanged(run: Run): boolean {
  const previous = run.previousWorker
  return !!previous && (previous.model !== run.model || previous.endpoint !== run.connection?.base)
}

async function backgroundRoute($: EngineInterface, loop: string) {
  const { owner, route, endpoint, workers, routerThread } = await getChat($)
  const turn = loop !== MAIN ? agents.get(loop) : [...turns.values()].findLast(run => run.sessionId === owner)
  const mode = turn?.mode ?? route.mode
  return { mode, turn, workers, routerThread, owner, model: route.main, endpoint }
}

function fromAnotherChat(turn: Run | undefined, owner: string): boolean {
  return !!turn && !turn.worker && turn.sessionId !== owner
}

export async function executionWebFetch($: EngineInterface, input: WebFetchInput, signal: AbortSignal) {
  const loop = input.agentId ?? MAIN
  const idle = await backgroundRoute($, loop)
  const turn = inFlight.get(loop) ?? idle.turn
  if (turn?.mode !== 'full' && idle.mode !== 'full') return
  if (signal.aborted || turn?.retired || fromAnotherChat(turn, idle.owner)) return { deny: 'Request cancelled.' }
  return { deny: 'WebFetch is unavailable in Router full mode.' }
}

async function sendBackground(
  $: EngineInterface, body: Body, next: Fetch[2],
  turn?: Run, idle?: Awaited<ReturnType<typeof backgroundRoute>>,
) {
  if (!body.model || body.model === 'default') return { deny: CHOOSE_NATIVE }
  if (!body.messages?.length || body.thread && body.thread.type !== 'create') return { deny: BLOCKED }
  if (turn && (turn.mode !== 'full' || turn.failure || workerRouteChanged(turn))) return { deny: BLOCKED }
  try {
    const model = turn?.model ?? idle?.model
    const connection = turn ? turn.connection : idle && await getConnection($, idle.endpoint, model)
    if (!model || !connection || turn?.modelInfo instanceof Error) return { deny: BLOCKED }
    const effort = body.thinking?.type === 'disabled' ? 'least' : undefined
    const { url, init } = await prepareRequest($, { ...body, thread: undefined }, model, effort, connection, turn?.modelInfo)
    const owner = await $.session.id()
    if (next.signal.aborted || turn?.retired || fromAnotherChat(turn, owner) || !turn && idle?.owner !== owner) return { deny: 'Request cancelled.' }
    const response = await next({ url, init })
    return response.value && !response.value.ok ? { deny: BLOCKED } : response
  } catch { return { deny: BLOCKED } }
}

function messageBody(raw: string, passthrough = false): Body | undefined {
  let body: Body
  try { body = JSON.parse(raw) } catch { return }
  if (!body || typeof body !== 'object' || Array.isArray(body)) return
  const { model, thread, tools, system, messages } = body
  if (model !== undefined && typeof model !== 'string') return
  if (passthrough && !isClaudeModel(model)) return { model }
  if (thread !== undefined && (!thread || typeof thread !== 'object' || Array.isArray(thread))) return
  if (messages !== undefined && (!Array.isArray(messages) || messages.some(row => !row ||
    (typeof row.content !== 'string' && (!Array.isArray(row.content) || row.content.some(block => !block)))))) return
  if (tools !== undefined && (!Array.isArray(tools) || tools.some(tool =>
    !tool || typeof tool !== 'object' || (tool.type !== undefined && typeof tool.type !== 'string')))) return
  if (system !== undefined && typeof system !== 'string' && (!Array.isArray(system) || system.some(block =>
    !block || typeof block !== 'object' || (block.text !== undefined && typeof block.text !== 'string')))) return
  return body
}

function continuesThread(body: unknown): boolean {
  return typeof body === 'string' && messageBody(body)?.thread?.type === 'continue'
}

export async function executionFetch($: EngineInterface, e: Fetch[1], next: Fetch[2]) {
  if (next.origin.plugin !== 'engine') return next(e)
  const path = /\/v1\/messages(?:\/(.*))?$/.exec(new URL(e.url).pathname)
  if (!path) return next(e)
  const headers = Object.fromEntries(Object.entries(e.init?.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v]))
  const agent = headers['x-claude-code-agent-id']
  const loop = agent || (headers['x-claude-code-agent-type'] ? forkedLoop() : MAIN)
  const tagged = 'x-claude-code-compaction' in headers
  const summary = tagged && !agent && compactions.size === 1 ? compactions.values().next().value : compactions.get(loop)
  // A precompute runs beside the chat. Its own request carries the whole conversation, so a continuation belongs to the current step.
  const besidePrecompute = !tagged && !!summary?.precompute && inFlight.has(loop) && continuesThread(e.init?.body)
  const compacting = tagged || !!summary && !besidePrecompute
  let run = compacting ? summary : inFlight.get(loop)
  if (run?.retired || next.signal.aborted) return { deny: 'Request cancelled.' }
  const ambiguous = !agent && (compacting ? compactions.size > 1 : !run && compactions.size > 0)
  if (ambiguous && [...compactions.values()].some(r => r.model || r.failure)) {
    return { deny: 'Cannot match this compaction to one conversation. Retry when the other compaction finishes.' }
  }
  const idle = !run ? await backgroundRoute($, loop).catch(() => undefined) : undefined
  const mode = run?.mode ?? idle?.mode
  if (!mode) return { deny: UNKNOWN_ROUTE }
  const foreign = !!run && !compacting && fromAnotherChat(run, await $.session.id())
  if (path[1] || typeof e.init?.body !== 'string') return mode === 'full' || foreign ? { deny: BLOCKED } : next(e)
  const owner = run?.sessionId ?? idle?.owner
  const workers = loop === MAIN && !compacting && (mode !== 'full' || !run && !idle?.turn)
    ? [...agents.values()].filter(one => one.mode === 'full' && one.sessionId === owner) : []
  const passthrough = mode === 'off' && (run ? !run.previousWorker && !run.routerThread
    : !idle?.routerThread && !idle?.workers?.length && !!loop)
  const body = (foreign || workers.length) && messageBody(e.init.body) || messageBody(e.init.body, passthrough)
  if (!body) {
    if (run?.failure) return { deny: run.failure }
    return run?.model ? fail($, run, 'preparation', 'The request body is invalid.') : { deny: CHOOSE_NATIVE }
  }

  async function nativeRequest(request: Body, rewrite = false): ReturnType<Fetch[2]> {
    const { model } = request
    if (!model || model === 'default') return { deny: CHOOSE_NATIVE }
    if (mode === 'full') return { deny: BLOCKED }
    if (!await allowNativeModel($, e.url, model).catch(() => false)) {
      return { deny: !run ? OUTSIDE_STEP : compacting ? 'Router routing is off. ' + CHOOSE_NATIVE : CHOOSE_NATIVE }
    }
    const cleaned = withoutUnsignedThinking(request)
    return next(cleaned || rewrite ? { ...e, init: { ...e.init, body: cleaned ?? JSON.stringify(request) } } : e)
  }

  const tools = body.tools ?? []

  const beta = headers['anthropic-beta'] ?? ''
  const kind = headers['x-claude-1p-request-class']
  const serverOnly = !body.thread && tools.length > 0 && tools.every(tool => tool.input_schema === undefined)
  if (mode === 'full' && serverOnly) return { deny: 'Server-managed tools are unavailable in Router full mode.' }
  const side = beta.includes('auto-mode-classifier') || beta.includes('claude-code-side-query') ||
    headers['x-claude-code-request-class'] === 'auxiliary' || kind === 'followup-generation' || kind === 'summary-extraction' || serverOnly
  const bare = !compacting && !tools.length && !body.thread
  if (foreign && (side || bare)) return { deny: 'Request cancelled.' }
  if (workers.length && bare && !body.stream && body.messages) {
    if (new Set(workers.map(one => one.connection?.base)).size > 1) return { deny: BLOCKED }
    return sendBackground($, body, next, workers.at(-1))
  }

  if (passthrough && (!run || run.worker || compacting || !body.thread)) return next(e)

  if (!run && !idle?.turn) {
    if (agent && (!idle || idle.workers?.some(w => w.agentId === agent))) {
      return { deny: 'Cannot verify the subagent’s Router settings after a reload. Rerun this subagent.' }
    }
    if (!loop && [...inFlight.values()].some(r => r.forked && (r.model || r.failure))) {
      return { deny: 'Cannot match this request to one subagent. Rerun the affected subagents separately.' }
    }
  }
  if (!run || (!tagged && side)) {
    if (mode !== 'full') return nativeRequest(body)
    const turn = run ?? idle?.turn
    if (tagged || serverOnly || (!turn && loop !== MAIN)) return { deny: BLOCKED }
    return sendBackground($, body, next, turn, idle)
  }

  if (bare) {
    if (mode === 'full' && run.request && !body.stream && JSON.stringify(body.messages) !== JSON.stringify(run.sent)) {
      return sendBackground($, body, next, run)
    }
    const expected = run.stepModel === 'default' && body.model !== 'default' ? run.resolvedModel || run.stepModel : run.stepModel
    if (!matchesStepModel(body.model, expected)) return nativeRequest(body)
  }
  if (run.failure) return { deny: run.failure }
  if (workerRouteChanged(run)) return { deny: 'Router settings changed during this run. Rerun this subagent.' }
  if (run.request) return { deny: 'This Router request has already started and cannot be replayed. Start a new turn.' }
  if (!compacting && !matchesStepModel(body.model, run.stepModel)) {
    return run.model ? fail($, run, 'routing', 'The conversation request did not match the active Claude Code step.') : nativeRequest(body)
  }

  if (run.model && !compacting) {
    run.request = 'pending'
    run.sent = body.messages
  }
  const restart = !run.model && run.routerThread && !compacting && body.thread?.type === 'continue'
  let whole = body
  if (body.thread && body.thread.type !== 'create' && (run.model || restart)) {
    if (compacting || body.thread.type !== 'continue') return fail($, run, 'history', 'This conversation continuation is not supported.')
    const restored = await continuation($, run, loop, body, next.signal).catch(() => 'The conversation history could not be read.')
    if (next.signal.aborted || run.retired) return { deny: 'Request cancelled.' }
    if (typeof restored === 'string') return restart ? { deny: restored + ' Retry this message.' } : fail($, run, 'history', restored)
    whole = restored
    if (restart) whole.thread = { type: 'create' }
  }

  if (!run.model) {
    const response = await nativeRequest(whole, whole !== body)
    if (!compacting && !run.worker && response.value?.ok && !next.signal.aborted) await remember($, run, loop, whole)
    return response
  }
  if (!run.connection) return fail($, run, 'connection', INVALID_CONNECTION)
  whole.thread = undefined
  return sendToRouter($, run, run.connection, whole, next, compacting ? undefined : loop)
}

async function continuation($: EngineInterface, run: Run, loop: string, body: Body, signal: AbortSignal): Promise<Body | string> {
  const cached = history.get(historyKey(run.sessionId, loop))
  const added = body.messages ?? []
  const userUpdate = added.some(message => message.role === 'user') &&
    added.every(message => message.role === 'user' || message.role === 'system')
  const template = continuationTemplate(body, cached?.request)
  if (!template) return PARTIAL_REQUEST
  if (!cached) {
    if (!userUpdate) return PARTIAL_REQUEST
    if (run.worker) {
      const results = added.some(row => row.role === 'user' && Array.isArray(row.content) && row.content.some(b => b.type === 'tool_result'))
      if (!run.previousWorker || loop === MAIN || !results) return PARTIAL_REQUEST
    }
  }
  const entry = cached ?? templateOnly(template)
  const before = entry.request
  const complete = (messages: Body['messages']): Body => ({
    ...body, ...template, thread: undefined, messages,
  })
  const sameTurn = entry.turnId !== undefined && entry.turnId === run.turnId
  const current = loop === MAIN && userUpdate && await continuesRememberedReply($, entry)
  if (sameTurn && userUpdate && before.messages?.length && entry.rows?.length && (run.worker || current)) {
    const reply = matchingReply(entry.rows, added)
    if (reply && (run.worker || Array.isArray(reply.content) && reply.content.some(block => block.type === 'tool_use'))) {
      if (!run.worker && run.sessionId !== await $.session.id()) return 'The chat changed before its continuation could be sent.'
      return complete([...before.messages, reply, ...added])
    }
  }
  if (run.workflow) return 'The workflow agent’s previous reply could not be matched to this request.'

  if (signal.aborted || run.sessionId !== await $.session.id()) return 'The chat changed before its continuation could be sent.'

  const keepPrefix = userUpdate && before.messages?.length && (current || sameTurn && (run.worker || !entry.replyUuid))
  const source = { as: 'api' as const, ...(loop !== MAIN ? { agentId: loop } : {}) }
  const tail = keepPrefix
    ? await $.session.messages({ ...source, last: Math.min(4096, added.length + 1) }).catch(() => undefined)
    : undefined
  const transcript = Array.isArray(tail) && tail.some(row => row.role === 'assistant' && row.content !== undefined)
    ? tail : await $.session.messages(source)
  if (run.sessionId !== await $.session.id()) return 'The chat changed before its continuation could be sent.'
  const messages = Array.isArray(transcript) ? transcript : []
  if ((!keepPrefix && messages.length >= 4096) || (!cached && messages[0]?.role !== 'user')) return PARTIAL_REQUEST
  const lastAssistant = messages.findLastIndex(message => message.role === 'assistant')
  const reply = messages[lastAssistant]
  if (!reply) return run.worker && entry.rows?.length
    ? 'The subagent’s previous reply could not be matched to this request.' : 'The previous assistant response is unavailable.'
  if (userUpdate) {
    if (!toolResultsMatch(reply, added)) return 'The tool results do not match the previous assistant response.'
    const prefix = keepPrefix ? before.messages : messages.slice(0, lastAssistant)
    return complete([...(prefix ?? []), reply, ...added])
  }
  if (added.length && JSON.stringify(messages.slice(-added.length)) === JSON.stringify(added)) {
    return complete(messages)
  }
  return 'This continuation cannot be reconstructed safely.'
}

async function sendToRouter($: EngineInterface, run: Run, connection: Connection, whole: Body, next: Fetch[2], loop?: string) {
  run.requestId = undefined
  let request: Awaited<ReturnType<typeof prepareRequest>>
  try {
    if (run.modelInfo instanceof Error) throw run.modelInfo
    request = await prepareRequest($, whole, run.model, run.effort, connection, run.modelInfo)
  } catch (error) {
    if (next.signal.aborted) return { deny: 'Request cancelled.' }
    if (error instanceof RouterConnectionError) return fail($, run, 'connection', error.message)
    return fail($, run, 'preparation', error instanceof Error ? error.message : 'Could not prepare the Router request.',
      error instanceof RouterRequestError ? error.response : undefined)
  }
  run.modelInfo = request.capabilities
  if (next.signal.aborted || run.retired) return { deny: 'Request cancelled.' }
  let response: Awaited<ReturnType<typeof next>>
  try {
    response = await next({ url: request.url, init: request.init })
  }
  catch (error) {
    if (next.signal.aborted) throw error
    return fail($, run, 'connection', new RouterConnectionError(connection.base).message)
  }
  if (response.value?.ok) {
    run.requestId = header(response.value.headers, 'x-request-id') || undefined
    announceSwitch($, run, response.value)
    if (loop && !run.retired && !run.failure && !next.signal.aborted) {
      run.request = 'accepted'
      await remember($, run, loop, whole)
      if (run.worker && run.turnId && run.routing !== 'confirmed') await updateWorker($, loop, run.turnId, run)
      run.routing = 'confirmed'
    }
    if (run.previousConnectionIssue && run.previousConnectionIssue === new RouterConnectionError(connection.base).message) {
      const base = connection.base
      await updateView($, state => state.owner === run.sessionId && state.endpoint === base && state.connectionIssue === run.previousConnectionIssue
        ? { ...state, connectionIssue: undefined } : state).catch(() => undefined)
      run.previousConnectionIssue = undefined
    }
    return response
  }
  if (next.signal.aborted) return response
  if (!response.value) {
    await fail($, run, 'host', 'The host blocked this request.')
    run.failure = response.deny ?? 'The host stopped this request. Start a new turn.'
    return response
  }
  return fail($, run, 'response', 'Router rejected the request.', response.value)
}
