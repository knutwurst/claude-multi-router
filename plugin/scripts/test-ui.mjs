import assert from 'node:assert/strict'
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises'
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
    '--noCheck', '--jsx', 'react', '--jsxFactory', 'h', '--outDir', dist, 'hooks/ui.tsx'], { cwd: root, encoding: 'utf8' })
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
    { name: 'only-other', displayName: 'Pool only · other', efforts: [] },
    { name: 'only', displayName: 'Pool only · example-long', efforts: ['low'] },
  ]
  const calls = []
  const actions = Object.fromEntries(['setMode', 'setModel', 'setEffort', 'setOpenMenu'].map(name => [name, async value => { calls.push([name, value]) }]))
  const render = (preferences, extra = {}, surface = 'desktop', bodyColumns = 84) => renderUI($, { surface, component: 'AbovePrompt', props: { bodyColumns, maxRows: 20 } },
    { preferences, route: route(preferences), models, notice: '', endpoint: '', ...extra }, actions)
  const flat = node => typeof node === 'object' ? [node, ...node.children.flatMap(flat)] : []
  const controls = tree => tree.children[0].children
  const layout = tree => controls(tree).map(slot => [slot.props.key, slot.props.width])
  const named = (tree, type) => flat(tree).filter(node => node.type === type)
  const clean = label => label.replace(/[\u2002\u00a0]+$/, '')

  const base = { enabled: true, mode: 'full', model: 'pool', fullEffort: 'high' }
  const states = [base, { ...base, mode: 'subagent' }, { ...base, enabled: false }, { ...base, model: 'plain' }, { ...base, model: null, enabled: false }]
  const expected = layout(render(base))
  assert.deepEqual(expected.map(([key]) => key), ['status', 'service-slot', 'model-slot', 'reasoning-effort-slot', 'mode'])
  for (const state of states) {
    const tree = render(state)
    assert.deepEqual(layout(tree), expected, 'controls keep their place')
    assert.equal(tree.children.length, 1, 'the bar has one row')
    assert.equal(named(tree, 'Select').length, 3)
    assert.equal(named(tree, 'Button').length, 3)
    assert.equal(named(tree, 'Text').length, 0)
  }
  const [services, ...selects] = named(render(base), 'Select')
  assert.deepEqual(services.props.options.map(option => clean(option.label)), ['Codex with Pool', 'DeepSeek', 'Pool only'])
  assert.equal(services.props.value, 'Codex with Pool')
  assert.deepEqual(selects.map(node => node.props.value), ['pool', 'high'])
  assert.deepEqual(selects[0].props.options.map(option => clean(option.label)), ['example-long'])
  assert.equal(services.props.options.find(option => option.value === 'Codex with Pool').label.replace(/[\u2002\u00a0]+$/, ''), 'Codex with Pool')
  const deepseek = render({ ...base, model: 'plain' })
  const deepseekSelect = named(deepseek, 'Select')[1]
  assert.deepEqual(deepseekSelect.props.options.map(option => clean(option.label)), ['deepseek-v4-pro', 'deepseek-flash'])
  assert.equal(deepseekSelect.props.options[0].label.replace(/[\u2002\u00a0]+$/, ''), 'deepseek-v4-pro', 'the model field keeps the full pro label')
  assert.equal(deepseekSelect.props.options[1].label.replace(/[\u2002\u00a0]+$/, ''), 'deepseek-flash', 'the model field keeps the full flash label')
  const row = controls(deepseek)
  assert.equal(row.findIndex(slot => slot.props.key === 'reasoning-effort-slot'), row.findIndex(slot => slot.props.key === 'mode') - 1, 'effort sits beside the mode buttons')
  const wide = named(render(base, {}, 'desktop', 120), 'Select')[1].props.options[0].label
  assert.ok(wide.length > selects[0].props.options[0].label.length, 'the model field grows with the bar')
  const narrow = named(render(base, {}, 'desktop', 40), 'Select')[1].props.options[0].label
  assert.ok(narrow.length < selects[0].props.options[0].label.length)

  const active = state => named(render(state), 'Svg').slice(1).map(node => node.props.source.includes('font-weight="600"'))
  assert.deepEqual(active({ ...base, enabled: false }), [true, false, false])
  assert.deepEqual(active({ ...base, mode: 'subagent' }), [false, true, false])
  assert.deepEqual(active(base), [false, false, true])
  const buttons = named(render(base), 'Button')
  assert.deepEqual(buttons.map(node => node.props.label), ['Off', 'Subagents', 'On'])
  await services.props.onSelect('Pool only')
  assert.deepEqual(calls.splice(0), [['setModel', 'only']], 'a service change keeps the model name')
  await services.props.onSelect('Codex with Pool')
  assert.deepEqual(calls, [])
  await selects[0].props.onSelect('plain')
  await selects[1].props.onSelect('low')
  for (const button of buttons) await button.props.onPress()
  assert.deepEqual(calls, [['setModel', 'plain'], ['setEffort', 'low'], ['setMode', 'never'], ['setMode', 'subagent'], ['setMode', 'full']])

  const dot = extra => named(render(base, extra), 'Svg')[0].props.alt
  assert.equal(dot({}), 'Checking the Router')
  assert.equal(dot({ isConnected: true }), 'Router connected')
  assert.equal(dot({ isConnected: false }), 'Router not reachable')
  assert.equal(render(base, { connectionIssue: 'Gateway is down.' }).children.length, 2, 'errors stay visible')
  assert.equal(render({ ...base, enabled: false }, { connectionIssue: 'Gateway is down.' }).children.length, 1)
  for (const state of states) assert.equal(named(render(state, {}, 'terminal'), 'Svg').length, 0)
  const terminal = render(base, {}, 'terminal')
  assert.equal(named(terminal, 'Select').length, 0, 'terminal keeps the custom picker')
  const draft = (preferences, extra = {}) => renderUI($, { surface: 'desktop', component: 'AbovePrompt', requestId: 'above-prompt-draft', props: { bodyColumns: 84, maxRows: 12 } },
    { preferences, route: route(preferences), models, notice: '', endpoint: '', ...extra }, actions)
  const unset = { ...base, model: null, enabled: false }
  const press = (tree, key) => named(tree, 'Button').find(node => node.props.key === key).props.onPress()
  calls.length = 0
  assert.equal(named(draft(unset), 'Select').length, 0, 'the app drops Select before the first message')
  const draftAt = (state, columns, list = models, extra = {}) => renderUI($, { surface: 'desktop', component: 'AbovePrompt', requestId: 'above-prompt-draft', props: { bodyColumns: columns, maxRows: 12 } },
    { preferences: state, route: route(state), models: list, notice: '', endpoint: '', isConnected: true, ...extra }, actions)
  const desktopAt = (state, columns) => renderUI($, { surface: 'desktop', component: 'AbovePrompt', requestId: 'above-prompt', props: { bodyColumns: columns, maxRows: 12 } },
    { preferences: state, route: route(state), models, notice: '', endpoint: '', isConnected: true }, actions)
  assert.deepEqual(named(draft(unset), 'Button').map(node => node.props.label), ['Codex with Pool ▾', 'Select a model ▾', 'Default ▾', 'Off', 'Subagents', 'On'])
  const shown = tree => named(tree, 'Button').slice(-3).map(node => flat(node).slice(1).map(one => [one.type, one.children.join(''), one.props.weight, one.props.dimColor]))
  assert.deepEqual(shown(draftAt(base, 71)), [[['Text', '○ Off', undefined, true]], [['Text', '○ Subagents', undefined, true]], [['Text', '● On', 'bold', false]]],
    'wide mode buttons show their labels and current mode')
  assert.deepEqual(shown(draftAt(base, 60)), [[['Text', '○', undefined, true]], [['Text', '○', undefined, true]], [['Text', '●', 'bold', false]]],
    'narrow mode buttons hide labels and preserve the active mark before the model title shortens')
  assert.equal(shown(draftAt({ ...base, mode: 'subagent' }, 60))[1][0][1], '●', 'the selected subagent mode remains marked')
  assert.deepEqual(named(draftAt(base, 60), 'Button').slice(-3).map(node => node.props.label), ['Off', 'Subagents', 'On'],
    'narrow mode buttons keep their accessible names')
  assert.deepEqual(shown(desktopAt(base, 60)), [[['Text', '○', undefined, true]], [['Text', '○', undefined, true]], [['Text', '●', 'bold', false]]],
    'the normal desktop prompt bar also collapses mode labels before dropdowns narrow')
  for (const state of [unset, { ...base, model: 'plain' }]) {
    const slots = controls(draft(state))
    assert.deepEqual(slots.map(slot => slot.props.width), [undefined, 15, 7, 11, undefined], 'service and effort keep a fixed width')
    for (const slot of slots) assert.equal(slot.props.flexShrink, 0, `${slot.props.key} never gets narrower than its text`)
    assert.ok(named(draft(state), 'Text').every(node => node.props.size === 'footnote'), 'the mode buttons are small')
  }
  assert.ok(!named(draft(unset, { openMenu: { key: 'model' } }), 'Button').some(node => node.props.key === 'model-option-'), 'the placeholder is no choice')
  await press(draft(unset), 'model')
  await press(draft(unset, { openMenu: { key: 'model' } }), 'model-option-pool')
  await press(draft(unset, { openMenu: { key: 'service' } }), 'service-option-DeepSeek')
  await press(draft(base, { openMenu: { key: 'reasoning-effort' } }), 'reasoning-effort-option-low')
  assert.deepEqual(calls, [['setOpenMenu', { key: 'model' }], ['setOpenMenu', null], ['setModel', 'pool'],
    ['setOpenMenu', null], ['setModel', 'plain'], ['setOpenMenu', null], ['setEffort', 'low']])
  const title = tree => named(tree, 'Button').find(node => node.props.key === 'model').props.label
  assert.equal(title(draftAt({ ...base, model: 'plain' }, 71)), 'deepseek-v4-pro ▾', 'the usual width shows the whole name')
  assert.equal(title(draftAt({ ...base, model: 'plain' }, 59)), 'deepseek-v4-pro ▾', 'mode labels collapse before the model name truncates')
  assert.match(title(draftAt({ ...base, model: 'plain' }, 44)), /^deep.*… ▾$/, 'the model name truncates after mode labels collapse')
  assert.deepEqual(controls(draftAt(base, 59)).map(slot => slot.props.width), [undefined, 15, 7, 11, undefined], 'narrow mode keeps dropdown widths unchanged')
  for (const key of ['service', 'model', 'reasoning-effort']) {
    const tree = draftAt(base, 71, models, { openMenu: { key } })
    assert.deepEqual(tree.children.map(node => node.props.key), ['controls', 'draft-list'], 'an open list sits below the buttons')
    assert.ok(!named(tree.children[0], 'Button').some(node => node.props.key.includes('-option-')), 'an open list never widens the row')
  }
  if (process.env.ROUTER_DRAFT_DUMP) {
    const efforts = ['low', 'medium', 'high', 'xhigh']
    const all = ['DeepSeek · deepseek-v4-pro', 'DeepSeek · deepseek-flash', 'Codex · gpt-6-luna', 'Codex · gpt-5.6-luna', 'Codex with Pool · gpt-6-luna', 'Codex with Pool · gpt-5.6-luna', 'Pool only · gpt-5.6-luna', 'Codex with Pool · a-very-long-model-name-2027'].map(name => ({ name, displayName: name, efforts }))
    const rows = []
    for (const width of [820, 740, 656, 620, 580, 540, 500, 460, 420]) for (const model of [null, ...all.map(one => one.name)]) for (const fullEffort of [null, 'xhigh']) for (const mode of ['off', 'subagent', 'full']) {
      if (!model && (fullEffort || mode !== 'off')) continue
      const state = { ...base, model, fullEffort, enabled: mode !== 'off', mode: mode === 'off' ? 'full' : mode }
      const ordered = model ? all : all.slice(4)
      for (const key of [undefined, 'service', 'model', 'reasoning-effort']) rows.push({ width, model, fullEffort, mode, open: key ?? '', tree: draftAt(state, Math.trunc((width - 24) / 8.8), ordered, key ? { openMenu: { key } } : {}) })
    }
    await writeFile(process.env.ROUTER_DRAFT_DUMP, JSON.stringify(rows))
  }
  if (process.env.ROUTER_UI_DUMP) await writeFile(process.env.ROUTER_UI_DUMP, JSON.stringify([render({ ...base, enabled: false }, { isConnected: true }), render({ ...base, mode: 'subagent' }, { isConnected: true }), render({ ...base, model: 'plain' }, { isConnected: true }), render(base, { isConnected: false })]))
  console.log('Router bar layout tests passed')
} finally { await rm(temp, { recursive: true, force: true }) }
