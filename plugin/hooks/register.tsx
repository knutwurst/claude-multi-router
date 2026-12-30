import type { EngineInterface, Register } from 'claude-code'
import { modelForMode } from './settings'
import type { Preferences, Thinking } from '../types'
import { getConnection, RouterConnectionError, showModel } from './gateway'
import { loadCatalog } from './discovery'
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
  try {
    const chat = await getChat($)
    if (reason === 'session' && !chat.preferences.enabled) return
    const { models, connectionIssue } = await loadCatalog($, chat.preferences.enabled ? chat.route.model : undefined)
    if (version !== refreshVersion || await $.session.id() !== owner) return
    await updateView($, state => ({ ...state, models, connectionIssue }))
  } catch (error) {
    if (version !== refreshVersion || await $.session.id() !== owner) return
    await updateView($, current => ({ ...current, connectionIssue: message(error) }))
  }
}

async function openSettings($: EngineInterface, view: 'desktop' | 'settings' | 'model') {
  await updateView($, current => ({ ...current, settingsOpen: true, openMenu: view === 'model' ? { key: 'model' } : null }))
  if (view === 'desktop' || view === 'model') void refresh($, 'picker').catch(() => undefined)
}

async function showTerminalModels($: EngineInterface, owner?: string) {
  if (owner !== undefined && await $.session.id() !== owner) return
  await updateView($, current => ({ ...current, settingsOpen: false, openMenu: null, pickerQuery: '' }))
  const opened = await $.ui.open({ id: 'router-model', title: 'Router models', focus: true, closeOnEscape: true, rows: 12 }).catch(() => undefined)
  if (!opened?.isPlaced) {
    await $.ui.close({ id: 'router-model' }).catch(() => undefined)
    return openSettings($, 'model')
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
  const saved = await saveChat($, id, patch.model ? { ...patch,
    ...(patch.model !== chat.route.model ? { fullEffort: undefined } : {}),
    enabled: true, mode: chat.route.mode === 'subagent' ? 'subagent' : 'full' } : patch, chat)
  if (selection !== undefined && id === await $.session.id()) {
    if (confirmed) await updateView($, state => state.owner !== id
      ? state : { ...state, models: state.models.some(m => m.name === confirmed.name) ? state.models.map(m => m.name === confirmed.name ? confirmed : m) : [...state.models, confirmed], connectionIssue: undefined })
    if (saved.route.worker !== chat.route.worker) $.ui.invalidate('tool.describe')
  }
  return saved
}

async function change($: EngineInterface, patch: Partial<Preferences>, owner: string) {
  try { await persist($, patch, owner) }
  catch (error) {
    if (await $.session.id() !== owner) return
    if (error instanceof RouterConnectionError) {
      await updateView($, current => ({ ...current, connectionIssue: error.message, notice: '' }))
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
    await $.command.register({ name: 'router', description: 'Choose a Router model and reasoning effort for this chat', argumentHint: '[model [ID] | ollama NAME | effort default|low|medium|high|xhigh|max|ultra|persistent|off|on | full | subagent | off]', immediate: true })
    const started = await next(e)
    await refresh($).catch(() => undefined)
    return started
  })

  on('classic.SessionStart', async ($, e, next) => {
    const result = await next(e)
    await refresh($)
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
        const surface = await commandSurface($)
        if (command === 'model' && surface === 'terminal') await showTerminalModels($)
        else await openSettings($, surface === 'desktop' ? 'desktop' : command === 'model' ? 'model' : 'settings')
        return {}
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
      } else throw new Error('Usage: /router model [ID], /router ollama NAME, /router effort default|low|medium|high|xhigh|max|ultra|persistent|off|on, /router full, /router subagent, or /router off.')
      if (await $.env.get('CLAUDE_CODE_ENTRYPOINT') === 'claude-desktop') return {}
      const { mode, model } = saved.route
      if (mode === 'off') return { text: 'Router · Off · Claude Code uses its own model for this chat and its subagents.', isTextDisplayOnly: true }
      const current = await readView($)
      return { text: `Router · ${modeLabels[mode]} · ${current.models.find(m => m.name === model)?.displayName ?? model} · Reasoning effort: ${saved.preferences.fullEffort ?? 'default'}. Chat context, project contents, and tool results may be sent to this service.`, isTextDisplayOnly: true }
    } catch (error) { return { text: message(error), isTextDisplayOnly: true, exitCode: 1 } }
  })

  on('prompt.submit', async ($, e, next) => {
    if (e.isMeta || e.command || !(['composer', 'bridge', 'sdk'].includes(e.origin.kind) || e.origin.kind === 'plugin' && e.origin.asUser)) return next(e)
    const chat = await getChat($)
    const { main } = chat.route
    if (main && e.attachments?.some(item => item.type === 'image')) {
      const model = await getConnection($, chat.endpoint, main).then(connection => showModel($, connection, main)).catch(() => undefined)
      if (model?.vision === false) return { drop: 'Choose a Router model with image support to send an image.' }
    }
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
      showTerminalModels: () => showTerminalModels($, owner),
      setMode: value => change($, value === 'never' ? { enabled: false } : { enabled: true, mode: value }, owner),
      setModel: model => change($, { model }, owner),
      setEffort: effort => change($, { fullEffort: effort === 'default' ? undefined : effort as Thinking }, owner),
      toggleSettings: async () => {
        if (await $.session.id() !== owner) return
        if (!state.settingsOpen) return openSettings($, e.surface === 'desktop' ? 'desktop' : 'settings')
        await updateView($, current => ({ ...current, settingsOpen: false, openMenu: null }))
      },
      setOpenMenu: async openMenu => {
        if (await $.session.id() !== owner) return
        const openingModel = openMenu?.key === 'model' && (await readView($)).openMenu?.key !== 'model'
        await updateView($, current => ({ ...current, openMenu }))
        if (openingModel) void refresh($, 'picker').catch(() => undefined)
      },
    })
  })
}
