import assert from 'node:assert/strict'
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const temp = await mkdtemp(join(tmpdir(), 'router-ui-tests-'))
try {
  const dist = join(temp, 'hooks')
  const compiled = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'),
    '--ignoreConfig', '--target', 'ES2022', '--module', 'ESNext', '--moduleResolution', 'Bundler', '--skipLibCheck',
    '--noCheck', '--jsx', 'react', '--jsxFactory', 'h', '--outDir', dist, 'hooks/register.tsx'], { cwd: root, encoding: 'utf8' })
  if (compiled.error) throw compiled.error
  if (compiled.status !== 0) throw new Error(compiled.stderr || compiled.stdout)
  await writeFile(join(temp, 'package.json'), '{"type":"module"}')
  for (const file of await readdir(dist)) {
    const source = await readFile(join(dist, file), 'utf8')
    await writeFile(join(dist, file), source.replace(/(from\s+['"]\.{1,2}\/[^'"]+)(['"])/g, '$1.js$2'))
  }
  globalThis.h = (type, props, ...children) => ({ type, props: props ?? {}, children: children.flat(Infinity).filter(x => x != null && x !== false) })
  const { renderUI } = await import(pathToFileURL(join(dist, 'ui.js')).href)
  const { route } = await import(pathToFileURL(join(dist, 'settings.js')).href)
  const $ = { ui: { resolve: () => ({ Box: 'Box', Button: 'Button', Input: 'Input', Select: 'Select', Text: 'Text', Svg: 'Svg' }) } }
  const models = [
    { name: 'pool', displayName: 'Codex with Pool · example-long', efforts: ['low', 'high'] },
    { name: 'plain', displayName: 'DeepSeek · deepseek-v4-pro', efforts: [] },
    { name: 'flash', displayName: 'DeepSeek · deepseek-flash', efforts: [] },
    { name: 'only-other', displayName: 'Codex Pool · other', efforts: [] },
    { name: 'only', displayName: 'Codex Pool · example-long', efforts: ['low'] },
  ]
  const calls = []
  const actions = Object.fromEntries(['setMode', 'setService', 'setModel', 'setEffort', 'setOpenMenu', 'toggleFavorite', 'setFavorite'].map(name => [name, async (...values) => { calls.push([name, ...values]) }]))
  const render = (preferences, extra = {}, surface = 'desktop', bodyColumns = 84) => renderUI($, { surface, component: 'AbovePrompt', props: { bodyColumns, maxRows: 20 } },
    { preferences, route: route(preferences), models, notice: '', endpoint: '', ...extra }, actions)
  const flat = node => typeof node === 'object' ? [node, ...node.children.flatMap(flat)] : []
  const named = (tree, type) => flat(tree).filter(node => node.type === type)
  const words = node => flat(node).flatMap(one => one.children.filter(child => typeof child === 'string')).join(' ')
  const button = (tree, key) => named(tree, 'Button').find(node => node.props.key === key)
  const slot = (tree, key) => flat(tree).find(node => node.props?.key === key)
  const press = (tree, key) => button(tree, key).props.onPress()
  const modeWords = tree => ['never', 'subagent', 'full'].map(mode => words(button(tree, `mode-${mode}`)))
  const activeModes = tree => ['never', 'subagent', 'full'].map(mode => named(button(tree, `mode-${mode}`), 'Text')[0].props.weight === 'semibold')

  const base = { enabled: true, mode: 'full', model: 'pool', fullEffort: 'high' }
  const unset = { ...base, model: null, enabled: false }
  const states = [base, { ...base, mode: 'subagent' }, { ...base, enabled: false }, { ...base, model: 'plain' }, unset]
  const draftAt = (state, columns = 84, extra = {}) => renderUI($, { surface: 'desktop', component: 'AbovePrompt', requestId: 'above-prompt-draft', props: { bodyColumns: columns, maxRows: 12 } },
    { preferences: state, route: route(state), models, notice: '', endpoint: '', ...extra }, actions)
  const keys = ['service', 'model', 'reasoning-effort']
  for (const state of states) for (const columns of [30, 45, 60, 84, 140]) for (const isDraft of [true, false]) {
    const tree = isDraft ? draftAt(state, columns) : render(state, {}, 'desktop', columns)
    assert.equal(tree.children.length, state.model && !state.enabled ? 2 : 1, 'only Off adds a row')
    assert.deepEqual(named(tree, 'Select').map(node => node.props.key), isDraft ? [] : keys, 'only a running chat draws Select')
    assert.ok(named(tree, 'Button').every(node => named(node, 'Svg').length === 0), 'the app drops pictures inside buttons before the first message')
    assert.deepEqual(named(tree, 'Button').map(node => node.props.key), [...isDraft ? keys : [], ...state.model ? ['favorite'] : [], 'mode-never', 'mode-subagent', 'mode-full'])
    assert.deepEqual(named(tree, 'Button').slice(-3).map(node => node.props.label), ['Off', 'Subagents', 'On'], 'mode buttons keep their full accessible names')
    for (const key of ['service', 'model']) assert.equal(slot(tree, `${key}-slot`).props.flexShrink, 1, `${key} may shrink`)
    assert.equal(slot(tree, 'mode').props.flexShrink, 0, 'the switch never shrinks')
  }
  const selects = named(render(base, { openMenu: { key: 'model' } }), 'Select')
  assert.deepEqual(selects.map(node => node.props.value), ['Codex with Pool', 'pool', 'high'])
  assert.deepEqual(selects[1].props.options.map(one => one.label), ['example-long'])
  assert.equal(render(base, { openMenu: { key: 'model' } }).children.length, 1, 'a running chat opens the native list')
  await selects[0].props.onSelect('Codex Pool')
  await selects[1].props.onSelect('plain')
  await selects[2].props.onSelect('low')
  assert.deepEqual(calls.splice(0), [['setService', 'Codex Pool', 'only'], ['setModel', 'plain'], ['setEffort', 'low']])
  assert.deepEqual(['service', 'model', 'reasoning-effort'].map(key => button(draftAt(base), key).props.label), ['Codex with Pool', 'example-long', 'High'])
  assert.equal(button(draftAt(unset), 'model').props.label, 'Select a model')
  const wide = render(base, {}, 'desktop', 84), middle = render(base, {}, 'desktop', 54), narrow = render(base, {}, 'desktop', 30)
  assert.deepEqual(modeWords(wide), ['Off', 'Subagents', 'On'])
  assert.deepEqual(modeWords(middle), ['Off', 'Sub', 'On'], 'the switch shortens its label before the names shrink')
  assert.deepEqual([wide, middle, narrow].map(tree => slot(tree, 'controls').props.flexDirection), ['row', 'row', 'column'], 'only a very narrow bar takes two rows')
  assert.deepEqual(activeModes(render({ ...base, enabled: false })), [true, false, false])
  assert.deepEqual(activeModes(render({ ...base, mode: 'subagent' })), [false, true, false])
  assert.deepEqual(activeModes(render(base)), [false, false, true])

  const open = (state, key) => draftAt(state, 84, { openMenu: { key } })
  for (const key of ['service', 'model', 'reasoning-effort']) {
    const tree = open(base, key)
    assert.deepEqual(tree.children.map(node => node.props.key), ['controls', 'open-list'], 'an open list sits below the buttons')
    assert.ok(!named(tree.children[0], 'Button').some(node => node.props.key.includes('-option-')), 'an open list never widens the row')
  }
  const options = (state, key) => named(open(state, key).children[1], 'Button').map(node => node.props.label.slice(2))
  assert.deepEqual(options(base, 'service'), ['Codex with Pool', 'DeepSeek', 'Codex Pool'])
  assert.deepEqual(options({ ...base, model: 'plain' }, 'model'), ['deepseek-v4-pro', 'deepseek-flash'])
  assert.ok(!button(open(unset, 'model'), 'model-option-'), 'the placeholder is no choice')
  const run = async (tree, key) => { calls.length = 0; await press(tree, key); return calls.splice(0) }
  assert.deepEqual(await run(draftAt(unset), 'model'), [['setOpenMenu', { key: 'model' }]])
  assert.deepEqual(await run(open(base, 'model'), 'model'), [['setOpenMenu', null]])
  assert.deepEqual(await run(open(unset, 'model'), 'model-option-pool'), [['setOpenMenu', null], ['setModel', 'pool']])
  assert.deepEqual(await run(open(base, 'service'), 'service-option-Codex Pool'), [['setOpenMenu', null], ['setService', 'Codex Pool', 'only']], 'a service change keeps the model name')
  assert.deepEqual(await run(open(base, 'service'), 'service-option-Codex with Pool'), [['setOpenMenu', null]])
  assert.deepEqual(await run(open(base, 'reasoning-effort'), 'reasoning-effort-option-low'), [['setOpenMenu', null], ['setEffort', 'low']])
  for (const mode of ['never', 'subagent', 'full']) assert.deepEqual(await run(render(base), `mode-${mode}`), [['setMode', mode]])

  const favorites = [{ model: 'plain' }, { model: 'pool', effort: 'high' }, { model: 'gone' }]
  for (const surface of ['desktop', 'terminal']) {
    assert.equal(button(render(base, {}, surface), 'favorite').props.label, 'Add to favorites')
    assert.equal(button(render(base, { favorites }, surface), 'favorite').props.label, 'Remove from favorites')
  }
  const stars = named(render(base, { favorites }), 'Select').at(-1)
  assert.deepEqual([stars.props.key, stars.props.value, stars.props.options.map(one => one.label)],
    ['favorites', '', ['Favorites', '✓ Codex with Pool · example-long · High', 'DeepSeek · deepseek-v4-pro']], 'a missing model is not offered')
  assert.ok(!named(render(base, { favorites: [{ model: 'gone' }] }), 'Select').some(node => node.props.key === 'favorites'), 'no empty menu')
  calls.length = 0
  await stars.props.onSelect('')
  await stars.props.onSelect('pool')
  assert.deepEqual(calls.splice(0), [['setFavorite', { model: 'pool', effort: 'high' }]])
  assert.deepEqual(await run(draftAt(base, 84, { favorites, openMenu: { key: 'favorites' } }), 'favorites-option-plain'), [['setOpenMenu', null], ['setFavorite', { model: 'plain', effort: undefined }]])
  assert.deepEqual(await run(render(base, { favorites, openMenu: { key: 'favorites' } }, 'terminal'), 'favorites-option-plain'), [['setOpenMenu', null], ['setFavorite', { model: 'plain', effort: undefined }]])
  assert.deepEqual(await run(render(base), 'favorite'), [['toggleFavorite']])
  for (const columns of [30, 45, 60, 84, 140]) assert.equal(named(render(base, { favorites }, 'desktop', columns), 'Select').length, 4)

  const dot = extra => named(render(base, extra), 'Svg')[0].props.alt
  assert.equal(dot({}), 'Checking the Router')
  assert.equal(dot({ isConnected: true }), 'Router connected')
  assert.equal(dot({ isConnected: false }), 'Router not reachable')
  assert.equal(render(base, { connectionIssue: 'Gateway is down.' }).children.length, 2, 'errors stay visible')
  assert.equal(words(render({ ...base, enabled: false }, { connectionIssue: 'Gateway is down.' }).children[1]), 'The Router is off. Claude answers in this chat.')
  assert.equal(render(unset).children.length, 1, 'no note before the first choice')
  for (const state of states) assert.equal(named(render(state, {}, 'terminal'), 'Svg').length, 0)
  const terminal = render(base, {}, 'terminal')
  assert.equal(named(terminal, 'Select').length, 0, 'terminal keeps the custom picker')
  if (process.env.ROUTER_UI_DUMP) {
    const rows = []
    for (const width of [900, 740, 640, 560, 500, 460, 420, 380, 320]) for (const [index, state] of [base, { ...base, mode: 'subagent', model: 'plain' }, unset].entries())
      rows.push({ width, tree: index === 2 ? draftAt(state, Math.trunc((width - 24) / 8.8), { isConnected: true }) : render(state, { isConnected: true }, 'desktop', Math.trunc((width - 24) / 8.8)) })
    await writeFile(process.env.ROUTER_UI_DUMP, JSON.stringify(rows))
  }
  console.log('Router bar layout tests passed')

  const stub = join(temp, 'node_modules/claude-code')
  await mkdir(stub, { recursive: true })
  await writeFile(join(stub, 'package.json'), '{"type":"module","main":"index.js"}')
  await writeFile(join(stub, 'index.js'), `const states = new Map()
export const atom = (key, initial) => ({ key, initial })
export const read = async (_, one) => states.get(one) ?? one.initial
export const update = async (_, one, change) => { states.set(one, change(await read(_, one))) }
`)
  const { register } = await import(pathToFileURL(join(dist, 'register.js')).href)
  const hooks = []
  const on = (event, match, handler) => { hooks.push({ event, match: handler ? match : {}, handler: handler ?? match }); return { catch: () => {} } }
  register(on)
  const list = [
    { id: 'kimi-pro', display_name: 'Kimi · kimi-k3.1-pro' }, { id: 'kimi-flash', display_name: 'Kimi · kimi-k3.2-flash' },
    { id: 'astra', display_name: 'Codex with Pool · gpt-6.3-astra', reasoning_efforts: ['low', 'medium'] },
    { id: 'sol', display_name: 'Codex with Pool · gpt-6.2-sol', reasoning_efforts: ['low', 'medium'] },
  ]
  const stored = new Map()
  let session = 'one'
  let catalog = 'first'
  let tick
  let transcript = []
  const host = { ui: { ...$.ui, invalidate: () => {} }, env: { get: async name => name === 'HOME' ? '/fixture' : undefined },
    fs: { read: async () => JSON.stringify({ port: 17843, gateway_token: 'test', ollama: false, catalog }) },
    command: { register: async () => {} }, clock: { every: (_, run) => { tick = run; return { cancel: () => {} } } },
    store: { get: async key => stored.get(key), set: async (key, value) => { stored.set(key, structuredClone(value)) } },
    session: { id: async () => session, messages: async () => { if (!transcript) throw new Error('No session is bound.'); return transcript } },
    http: { fetch: async url => ({ ok: true, status: 200, headers: {}, text: url.endsWith('/health') ? 'OK' : JSON.stringify({ data: list }) }) } }
  const fire = event => hooks.find(one => one.event === event).handler(host, {}, async () => ({}))
  const bar = () => hooks.find(one => one.event === 'ui.render' && one.match.component === 'AbovePrompt')
    .handler(host, { surface: 'desktop', component: 'AbovePrompt', props: { bodyColumns: 84, maxRows: 20 } }, async () => ({}))
  const pick = async (key, value) => { await named(await bar(), 'Select').find(node => node.props.key === key).props.onSelect(value) }
  const chosen = async () => named(await bar(), 'Select').map(node => node.props.value)
  await fire('classic.SessionStart')
  await pick('model', 'kimi-flash')
  await pick('service', 'Codex with Pool')
  assert.deepEqual(await chosen(), ['Codex with Pool', 'astra', 'default'], 'an unknown service starts with its first model')
  await pick('model', 'sol')
  await pick('reasoning-effort', 'medium')
  await pick('service', 'Kimi')
  assert.deepEqual(await chosen(), ['Kimi', 'kimi-flash', 'default'], 'Kimi returns with its last model')
  await pick('service', 'Codex with Pool')
  assert.deepEqual(await chosen(), ['Codex with Pool', 'sol', 'medium'], 'model and effort return together')
  await pick('reasoning-effort', 'default')
  await pick('service', 'Kimi')
  await pick('service', 'Codex with Pool')
  assert.deepEqual(await chosen(), ['Codex with Pool', 'sol', 'default'], 'the default effort is a choice too')
  await pick('reasoning-effort', 'medium')
  session = 'two'
  await fire('classic.SessionStart')
  await pick('model', 'kimi-pro')
  await pick('service', 'Codex with Pool')
  assert.deepEqual(await chosen(), ['Codex with Pool', 'sol', 'medium'], 'a new chat knows the last choice of a service')
  await pick('service', 'Kimi')
  list.splice(3, 1)
  session = 'three'
  await fire('classic.SessionStart')
  await pick('model', 'kimi-flash')
  await pick('service', 'Codex with Pool')
  assert.deepEqual((await chosen())[1], 'astra', 'a removed model falls back')
  for (const key of ['last-choice-v1:Kimi', 'last-choice-v1:Codex%20with%20Pool']) stored.set(key, { model: 7, effort: 'odd' })
  await pick('service', 'Kimi')
  assert.deepEqual((await chosen())[1], 'kimi-pro', 'a damaged entry is ignored')
  console.log('Service memory tests passed')

  const settle = () => new Promise(resolve => setTimeout(resolve, 20))
  const services = async () => named(await bar(), 'Select')[0].props.options.map(one => one.value)
  session = 'favorites'
  await fire('session.start')
  list.push({ id: 'vaaya', display_name: 'Vaaya · free' })
  tick()
  await settle()
  assert.ok(!(await services()).includes('Vaaya'), 'an unchanged stamp loads nothing')
  catalog = 'second'
  tick()
  await settle()
  assert.ok((await services()).includes('Vaaya'), 'a new service appears in an open chat')
  const star = async () => button(await bar(), 'favorite').props.onPress()
  const favoriteLabels = async () => named(await bar(), 'Select').find(node => node.props.key === 'favorites')?.props.options.slice(1).map(one => one.label)
  await pick('model', 'kimi-pro')
  await star()
  await pick('service', 'Codex with Pool')
  await pick('model', 'astra')
  await pick('reasoning-effort', 'low')
  await star()
  await pick('reasoning-effort', 'medium')
  assert.deepEqual(await favoriteLabels(), ['Kimi · kimi-k3.1-pro', '✓ Codex with Pool · gpt-6.3-astra · Medium'], 'a favorite follows the last effort')
  await pick('favorites', 'kimi-pro')
  assert.deepEqual((await chosen()).slice(0, 3), ['Kimi', 'kimi-pro', 'default'])
  await pick('favorites', 'astra')
  assert.deepEqual((await chosen()).slice(0, 3), ['Codex with Pool', 'astra', 'medium'])
  session = 'favorites-two'
  await fire('classic.SessionStart')
  assert.equal((await favoriteLabels()).length, 2, 'all chats share the favorites')
  await pick('favorites', 'astra')
  await star()
  await pick('favorites', 'kimi-pro')
  await star()
  assert.equal(await favoriteLabels(), undefined)
  const { loadCatalog } = await import(pathToFileURL(join(dist, 'discovery.js')).href)
  const fetchList = async url => ({ ok: true, status: 200, headers: {}, text: url.endsWith('/health') ? 'OK' : url.endsWith('/api/tags') ? '{"models":[{"name":"local"}]}'
    : JSON.stringify({ data: [{ id: 'a' }, { id: 'b', after_ollama: true }] }) })
  const mixed = await loadCatalog({ ...host, http: { fetch: fetchList }, fs: { read: async () => JSON.stringify({ port: 17843, gateway_token: 'test' }) } })
  assert.deepEqual(mixed.models.map(one => one.name), ['a', 'ollama-local:local', 'b'], 'Ollama sits at the place of its card')
  console.log('Favorites and catalog tests passed')

  const mode = async value => { await named(await bar(), 'Button').find(node => node.props.key === `mode-${value}`).props.onPress() }
  const setting = async id => {
    session = id
    await fire('classic.SessionStart')
    const { owner, preferences } = await getChat(host)
    assert.equal(owner, id)
    return preferences
  }
  const { getChat } = await import(pathToFileURL(join(dist, 'runtime.js')).href)
  const { initial } = await import(pathToFileURL(join(dist, 'settings.js')).href)
  await pick('service', 'Codex with Pool')
  await pick('model', 'astra')
  await pick('reasoning-effort', 'low')
  await mode('subagent')
  const subagent = { enabled: true, mode: 'subagent', model: 'astra', fullEffort: 'low' }
  assert.deepEqual(await setting('four'), subagent, 'a new chat starts with the last setting')
  assert.deepEqual(await chosen(), ['Codex with Pool', 'astra', 'low'])
  await getChat(host, 'pin')
  await setting('five')
  await mode('never')
  assert.deepEqual(await setting('six'), { ...subagent, enabled: false }, 'off carries over and keeps the model')
  assert.deepEqual(await setting('four'), subagent, 'a used chat keeps its own setting')
  await getChat(host, 'pin')
  assert.deepEqual(await setting('seven'), { ...subagent, enabled: false }, 'using an older chat does not change the last setting')
  for (const [menu, value] of [['service', 'Kimi'], ['model', 'astra'], ['favorites', 'kimi-pro']]) {
    await setting(`off-${menu}`)
    if (menu === 'model') await pick('service', 'Codex with Pool')
    if (menu === 'favorites') { await pick('service', 'Kimi'); await pick('model', 'kimi-pro'); await star(); await pick('service', 'Codex with Pool') }
    await mode('never')
    await pick(menu, value)
    const { preferences: { enabled, mode: picked } } = await getChat(host)
    assert.deepEqual([enabled, picked], [true, 'full'], `choosing a ${menu} turns the Router on`)
  }
  await star()
  await setting('reset')
  await pick('service', 'Codex with Pool')
  await pick('model', 'astra')
  await pick('reasoning-effort', 'low')
  await mode('never')
  transcript = undefined
  assert.deepEqual(await setting('starting'), initial)
  transcript = []
  assert.deepEqual((await chosen())[1], 'astra', 'the last setting appears once the session is ready')
  assert.equal((await getChat(host)).preferences.fullEffort, 'low')
  transcript = [{ role: 'user' }, { role: 'assistant' }]
  assert.deepEqual(await setting('older'), initial, 'an older chat without a setting stays off')
  transcript = []
  stored.set('last-setting-v1', { enabled: 'odd' })
  assert.deepEqual(await setting('eight'), initial, 'a damaged last setting is ignored')
  console.log('New chat setting tests passed')
} finally { await rm(temp, { recursive: true, force: true }) }
