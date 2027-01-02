import type { EngineInterface, Register } from 'claude-code'
import { lastChoice, modelForMode, readFavorites, rememberChoice, toggleFavorite, updateFavorite } from './settings'
import type { Preferences, RouterModel, SavedPreferences, Thinking } from '../types'
import { serviceOf } from './catalog'
import { catalogStamp, getConnection, RouterConnectionError, showModel, switchLoaded } from './gateway'
import { isReachable, loadCatalog } from './discovery'
import { endChat, getChat, notice, readView, saveChat, updateView } from './runtime'
import { modeLabels, renderUI, renderWelcome } from './ui'
import { executionCompact, executionComplete, executionFetch, executionSpawn, executionStep, executionWebFetch, forgetChat, recordResponse } from './execution'
import { modelReference } from './route'
import { pickerMenu } from './menu'

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Could not save the change. Please try again.'
}

let refreshVersion = 0
let selectionVersion = 0
let refreshedSession = ''
let watcher: { cancel: () => void } | undefined
const CHECK_INTERVAL = 10_000
let knownCatalog: unknown

async function commandSurface($: EngineInterface) {
  if (await $.env.get('CLAUDE_CODE_ENTRYPOINT') === 'claude-desktop') return 'desktop'
  const surfaces = await $.session.surfaces()
  return surfaces.includes('desktop') ? 'desktop' : surfaces.includes('terminal') ? 'terminal' : undefined
}

async function refresh($: EngineInterface, reason: 'session' | 'picker' = 'session') {
  const owner = await $.session.id()
  if (reason === 'session' && owner === refreshedSession) return
  const version = ++refreshVersion
  if (reason === 'session') refreshedSession = owner
  await syncFavorites($).catch(() => undefined)
  try {
    const catalog = await catalogStamp($)
    const chat = await getChat($)
    const { models, complete, connectionIssue } = await loadCatalog($, chat.route.model || undefined)
    if (version !== refreshVersion || await $.session.id() !== owner) return
    await updateView($, state => ({ ...state, models: models.length ? models : state.models, isConnected: complete, connectionIssue }))
    if (complete) knownCatalog = catalog
  } catch (error) {
    if (version !== refreshVersion || await $.session.id() !== owner) return
    await updateView($, current => ({ ...current, isConnected: false, connectionIssue: message(error) }))
  }
}

async function syncFavorites($: EngineInterface) {
  const favorites = await readFavorites($)
  if (JSON.stringify((await readView($)).favorites ?? []) !== JSON.stringify(favorites)) await updateView($, current => ({ ...current, favorites }))
}

async function checkConnection($: EngineInterface) {
  await syncFavorites($).catch(() => undefined)
  const { owner, route, isConnected, endpoint } = await getChat($, 'cached')
  const reachable = await isReachable($, route.model)
  // A new service or model in the Router app changes the stamp, so open chats list it without a reload.
  const isStale = reachable && await catalogStamp($) !== knownCatalog
  if (reachable === isConnected && !isStale || await $.session.id() !== owner) return
  if (reachable) return refresh($, 'picker')
  await updateView($, current => current.endpoint !== endpoint ? current : { ...current, isConnected: false,
    connectionIssue: 'The Router is not reachable. Start the Claude Multi Router app.' })
}

async function showTerminalModels($: EngineInterface, owner?: string) {
  if (owner !== undefined && await $.session.id() !== owner) return
  await updateView($, current => ({ ...current, openMenu: null, pickerQuery: '' }))
  const opened = await $.ui.open({ id: 'router-model', title: 'Router models', focus: true, closeOnEscape: true, rows: 12 }).catch(() => undefined)
  if (!opened?.isPlaced) {
    await $.ui.close({ id: 'router-model' }).catch(() => undefined)
    await updateView($, current => ({ ...current, openMenu: { key: 'model' } }))
  }
  void refresh($, 'picker').catch(() => undefined)
}

async function persist($: EngineInterface, patch: Partial<Preferences>, owner?: string) {
  const chat = await getChat($, 'cached')
  const id = chat.owner
  if (owner !== undefined && owner !== id) return chat
  if (patch.enabled === true && !patch.model && !chat.route.model) {
    throw new Error('Choose a Router model first.')
  }
  const selection = patch.model || 'enabled' in patch ? ++selectionVersion : undefined
  const connection = patch.model ? await getConnection($, chat.endpoint, patch.model) : undefined
  const confirmed = connection && patch.model ? await showModel($, connection, patch.model) : undefined
  if (id !== await $.session.id() || selection && selection !== selectionVersion) return getChat($, 'cached')
  const effort = 'fullEffort' in patch ? patch.fullEffort : chat.preferences.fullEffort
  const saved = await saveChat($, id, patch.model ? { ...patch, fullEffort: effort && confirmed?.efforts.includes(effort) ? effort : undefined,
    enabled: patch.enabled ?? true, mode: chat.route.mode === 'subagent' ? 'subagent' : 'full' } : patch, chat)
  if (patch.model || 'fullEffort' in patch) await remember($, confirmed ? [confirmed] : chat.models, saved.preferences)
  if ('fullEffort' in patch && !patch.model && saved.preferences.model) {
    await updateFavorite($, saved.preferences.model, saved.preferences.fullEffort).then(() => syncFavorites($)).catch(() => undefined)
  }
  if (selection !== undefined && id === await $.session.id()) {
    if (confirmed) await updateView($, state => state.owner !== id
      ? state : { ...state, models: state.models.some(m => m.name === confirmed.name) ? state.models.map(m => m.name === confirmed.name ? confirmed : m) : [...state.models, confirmed], connectionIssue: undefined })
    if (saved.route.worker !== chat.route.worker) $.ui.invalidate('tool.describe')
  }
  return saved
}

// A failed write only costs the memory for the next service change, not the selection itself.
async function remember($: EngineInterface, models: RouterModel[], preferences: SavedPreferences) {
  const model = models.find(row => row.name === preferences.model)
  if (model) await rememberChoice($, serviceOf(model.displayName ?? model.name).service, preferences).catch(() => undefined)
}

async function changeService($: EngineInterface, service: string, fallback: string, owner: string) {
  const { models, preferences } = await getChat($, 'cached')
  // Chats from before this memory existed keep their choice as well.
  await remember($, models, preferences)
  const last = await lastChoice($, service).catch(() => undefined)
  const known = last && models.some(row => row.name === last.model && serviceOf(row.displayName ?? row.name).service === service)
  await change($, { ...(known ? { model: last.model, fullEffort: last.effort } : { model: fallback }), enabled: preferences.enabled }, owner)
}

async function change($: EngineInterface, patch: Partial<Preferences>, owner: string) {
  try { await persist($, patch, owner) }
  catch (error) {
    if (await $.session.id() !== owner) return
    if (error instanceof RouterConnectionError) {
      await updateView($, current => ({ ...current, isConnected: false, connectionIssue: error.message, notice: '' }))
    } else await notice($, message(error))
  }
}

export const register: Register = on => {
  let described: { owner: string; worker: string } | undefined
  on('tool.describe', { tool: 'Agent' }, async ($, e, next) => {
    const result = await next(e)
    if (e.provider.plugin !== 'engine') return result
    const { owner, route: { worker } } = await getChat($, 'cached')
    const changed = !described || described.owner !== owner || described.worker !== worker
    described = { owner, worker }
    const note = worker ? `New subagents use ${modelReference(worker)} through the Router. The model argument still accepts Claude Code aliases.\n\n` : ''
    return { ...result, description: note + result.description, breakPromptCache: changed || result.breakPromptCache }
  })

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'router', description: 'Choose a Router model and reasoning effort for this chat', argumentHint: '[model [ID] | ollama NAME | load [NAME] | unload [NAME] | effort default|low|medium|high|xhigh|max|ultra|persistent|off|on | full | subagent | off]', immediate: true })
    const started = await next(e)
    await refresh($).catch(() => undefined)
    watcher?.cancel()
    watcher = $.clock.every(CHECK_INTERVAL, () => void checkConnection($).catch(() => undefined))
    return started
  })

  on('classic.SessionStart', async ($, e, next) => {
    const result = await next(e)
    await refresh($)
    await getChat($).catch(() => undefined)
    return result
  })

  on('session.end', async ($, e, next) => {
    selectionVersion++
    if (refreshedSession === e.sessionId) {
      refreshedSession = ''
      refreshVersion++
    }
    endChat(e.sessionId)
    forgetChat(e.sessionId)
    return next(e)
  })

  on('command.run', async ($, e, next) => {
    if (!['clear', 'new', 'reset', 'branch', 'resume'].includes(e.command)) return next(e)
    const result = await next(e)
    await refresh($)
    return result
  })

  on('command.run', { command: 'router' }, async ($, e, next) => {
    try {
      const [command = '', ...rest] = e.args.trim().split(/\s+/)
      if (!command || (command === 'model' && !rest.length)) {
        if (await commandSurface($) === 'terminal') await showTerminalModels($)
        else await refresh($, 'picker')
        return {}
      }
      if (command === 'load' || command === 'unload') {
        const current = (await getChat($, 'cached')).route.model
        const name = rest.join(' ') || (current?.startsWith('ollama-local:') ? current.slice('ollama-local:'.length) : '')
        const model = await switchLoaded($, name, command === 'load')
        return { text: command === 'load' ? `Ollama · ${model} is loaded.` : `Ollama · ${model} is unloaded.`, isTextDisplayOnly: true }
      }
      let saved
      if (command === 'ollama' && rest.length) saved = await persist($, { model: 'ollama-local:' + rest.join(' ') })
      else if (command === 'model') saved = await persist($, { model: e.args.trim().slice(command.length).trim() })
      else if (command === 'effort' && rest.length === 1 && ['default', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent', 'off', 'on'].includes(rest[0] ?? '')) {
        const chat = await getChat($, 'cached')
        const currentModel = (await readView($)).models.find(row => row.name === chat.route.model)
        const effort = rest[0] as Thinking | 'default'
        if (effort !== 'default' && !currentModel?.efforts.includes(effort)) {
          throw new Error('Choose an effort supported by the selected Router model.')
        }
        saved = await persist($, { fullEffort: effort === 'default' ? undefined : effort })
      }
      else if (!rest.length && command === 'off') saved = await persist($, { enabled: false })
      else if (!rest.length && (command === 'full' || command === 'subagent')) {
        saved = await persist($, { mode: command === 'full' ? 'full' : 'subagent', enabled: true })
      } else throw new Error('Usage: /router model [ID], /router ollama NAME, /router load [NAME], /router unload [NAME], /router effort default|low|medium|high|xhigh|max|ultra|persistent|off|on, /router full, /router subagent, or /router off.')
      if (await $.env.get('CLAUDE_CODE_ENTRYPOINT') === 'claude-desktop') return {}
      const { mode, model } = saved.route
      if (mode === 'off') return { text: 'Router · Off · Claude Code uses its own model for this chat and its subagents.', isTextDisplayOnly: true }
      const current = await readView($)
      return { text: `Router · ${modeLabels[mode]} · ${current.models.find(m => m.name === model)?.displayName ?? model} · Reasoning effort: ${saved.preferences.fullEffort ?? 'default'}.`, isTextDisplayOnly: true }
    } catch (error) { return { text: message(error), isTextDisplayOnly: true, exitCode: 1 } }
  })

  on('prompt.submit', async ($, e, next) => {
    if (e.isMeta || e.command || !(['composer', 'bridge', 'sdk'].includes(e.origin.kind) || e.origin.kind === 'plugin' && e.origin.asUser)) return next(e)
    const chat = await getChat($)
    const { main } = chat.route
    if (main && e.attachments?.some(item => item.type === 'image')) {
      const model = await getConnection($, chat.endpoint, main).then(connection => showModel($, connection, main)).catch(() => undefined)
      if (model?.vision === false) return { drop: `${model.displayName ?? main} cannot read images. Choose a model marked "reads images" with /router.` }
    }
    void refresh($, 'picker').catch(() => undefined)
    const result = await next(e)
    if (result.drop === undefined && chat.openMenu?.key === 'compact-mode') {
      await updateView($, current => current.owner === chat.owner && current.openMenu?.key === 'compact-mode'
        ? { ...current, openMenu: null } : current).catch(() => undefined)
    }
    return result
  })
  on('session.append', { door: 'response' }, recordResponse)

  on('agent.spawn', async ($, e, next) => executionSpawn($, e, next))
  on('turn.step', async function* ($, e, next) {
    return yield* executionStep($, e, next)
  })
  on('turn.complete', async ($, e, next) => executionComplete($, e, next))
  on('session.compact', async ($, e, next) => executionCompact($, e, next))
  on('tool.run', { tool: 'WebFetch' }, async ($, e, next) => {
    return await executionWebFetch($, e, next.signal) ?? next(e)
  }).catch((_, e, next) => next.called ? next(e) : { deny: 'Could not verify Router routing for WebFetch.' })
  on('http.fetch', async ($, e, next) => executionFetch($, e, next))
    .catch((_, e, next) => next.called ? next(e) : { deny: 'Could not verify Router routing for this request.' })

  on('ui.render', { component: 'Welcome' }, async ($, e, next) => {
    if (!e.props.isLive || e.props.agent) return next(e)
    const { owner, route: { main }, models, routingWarning } = await getChat($, 'cached')
    if (!main || routingWarning?.model === main && !routingWarning.worker) return next(e)
    return renderWelcome($, e, main, () => showTerminalModels($, owner), models.find(row => row.name === main))
  })

  on('ui.key', { component: ['Pane', 'AbovePrompt'], plugin: 'router', key: ['up', 'down'] }, async ($, e, next) => {
    if (e.ctrl || e.meta || e.shift) return next(e)
    if (e.component === 'Pane' ? e.requestId !== 'router-model' : (await readView($)).openMenu?.key !== 'model') return next(e)
    return next({ ...e, action: e.key === 'up' ? 'abovePrompt:previous' : 'abovePrompt:next' })
  })

  on('ui.render', { component: 'Pane', requestId: 'router-model' }, async ($, e) => {
    const state = await getChat($, 'cached')
    const model = modelForMode(state.preferences, 'full')
    const query = state.pickerQuery
    const options = state.models.map(one => ({ value: one.name, label: one.displayName ?? one.name }))
    return pickerMenu($, e, { key: 'model', query }, { key: 'model', label: 'Router model', value: model, options, searchable: true,
      onSelect: model => change($, { model }, state.owner),
    }, async openMenu => {
      if (await $.session.id() !== state.owner) return
      if (!openMenu) return $.ui.close({ id: 'router-model' })
      await updateView($, current => ({ ...current, pickerQuery: openMenu.query }))
    })
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const state = await getChat($, 'cached')
    const owner = state.owner
    return renderUI($, e, state, {
      setMode: value => change($, value === 'never' ? { enabled: false } : { enabled: true, mode: value }, owner),
      setService: (service, fallback) => changeService($, service, fallback, owner),
      setModel: model => change($, { model, enabled: state.preferences.enabled }, owner),
      setEffort: effort => change($, { fullEffort: effort === 'default' ? undefined : effort as Thinking }, owner),
      toggleFavorite: async () => {
        const { preferences: { model, fullEffort } } = await getChat($, 'cached')
        if (!model) return
        try { await toggleFavorite($, model, fullEffort) }
        catch (error) { return notice($, message(error)) }
        await syncFavorites($)
      },
      setFavorite: ({ model, effort }) => change($, { model, fullEffort: effort, enabled: state.preferences.enabled }, owner),
      setOpenMenu: async openMenu => {
        if (await $.session.id() !== owner) return
        const openingModel = openMenu?.key === 'model' && (await readView($)).openMenu?.key !== 'model'
        await updateView($, current => ({ ...current, openMenu }))
        if (openingModel) void refresh($, 'picker').catch(() => undefined)
      },
    })
  })
}
