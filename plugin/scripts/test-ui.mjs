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
  const $ = { ui: { resolve: () => ({ Box: 'Box', Button: 'Button', Input: 'Input', Select: 'Select', Text: 'Text' }) } }
  const models = [
    { name: 'pool', displayName: 'Codex with Pool · example-long', efforts: ['low', 'high'] },
    { name: 'plain', displayName: 'DeepSeek · example', efforts: [] },
  ]
  const calls = []
  const actions = Object.fromEntries(['setMode', 'setModel', 'setEffort', 'setOpenMenu'].map(name => [name, async value => { calls.push([name, value]) }]))
  const render = (preferences, extra = {}, surface = 'desktop') => renderUI($, { surface, component: 'AbovePrompt', props: { bodyColumns: 100, maxRows: 20 } },
    { preferences, route: route(preferences), models, notice: '', endpoint: '', ...extra }, actions)
  const flat = node => typeof node === 'object' ? [node, ...node.children.flatMap(flat)] : []
  const layout = tree => tree.children[0].children.map(slot => [slot.props.key, slot.props.width])

  const base = { enabled: true, mode: 'full', model: 'pool', fullEffort: 'high' }
  const states = [base, { ...base, mode: 'subagent' }, { ...base, enabled: false }, { ...base, model: 'plain' }, { ...base, model: null, enabled: false }]
  const expected = layout(render(base))
  assert.deepEqual(expected.map(([key]) => key), ['model-slot', 'reasoning-effort-slot', 'compact-mode-slot'])
  for (const state of states) {
    const tree = render(state)
    assert.deepEqual(layout(tree), expected, 'controls keep their place')
    assert.equal(tree.children.length, 1, 'the bar has one row')
    assert.equal(flat(tree).filter(node => node.type === 'Select').length, 3)
    assert.equal(flat(tree).some(node => ['Text', 'Button'].includes(node.type)), false)
  }
  const selects = flat(render(base)).filter(node => node.type === 'Select')
  assert.deepEqual(selects.map(node => node.props.value), ['pool', 'high', 'full'])
  assert.deepEqual(selects[2].props.options.map(option => option.label), ['Off', 'Subagents only', 'Full'])
  await selects[0].props.onSelect('plain')
  await selects[1].props.onSelect('low')
  await selects[2].props.onSelect('never')
  assert.deepEqual(calls, [['setModel', 'plain'], ['setEffort', 'low'], ['setMode', 'never']])
  assert.equal(render(base, { connectionIssue: 'Gateway is down.' }).children.length, 2, 'errors stay visible')
  assert.equal(render({ ...base, enabled: false }, { connectionIssue: 'Gateway is down.' }).children.length, 1)
  for (const state of states) assert.equal(render(state, {}, 'terminal').children[0].children.length, 3)
  console.log('Router bar layout tests passed')
} finally { await rm(temp, { recursive: true, force: true }) }
