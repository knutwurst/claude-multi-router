import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const temp = await mkdtemp(join(tmpdir(), 'router-hook-tests-'))
const dist = join(temp, 'hooks')

const compiled = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'),
  '--ignoreConfig', '--target', 'ES2022', '--module', 'ESNext', '--moduleResolution', 'Bundler', '--skipLibCheck',
  '--noCheck', '--outDir', dist, 'hooks/gateway.ts'], { cwd: root, encoding: 'utf8' })
if (compiled.error) throw compiled.error
if (compiled.status !== 0) throw new Error(compiled.stderr || 'TypeScript compilation failed')
for (const file of ['gateway.js', 'route.js', 'catalog.js']) {
  const target = join(dist, file)
  const source = await readFile(target, 'utf8')
  await writeFile(target, source.replace(/(from\s+['"]\.{1,2}\/[^'"]+)(['"])/g, '$1.js$2'))
}
const adapter = await import(pathToFileURL(join(dist, 'gateway.js')).href)

const requests = []
const models = [
  { id: 'codex:pool', display_name: 'Codex with Pool', reasoning_efforts: ['low','high'] },
  { id: 'deepseek-v4', display_name: 'DeepSeek V4' },
]
const base = 'http://127.0.0.1:17843'
const engine = { env: { get: async name => name === 'HOME' ? '/fixture' : undefined }, fs: {read: async () => JSON.stringify({port:17843,gateway_token:'test-token'})}, http: { fetch: async (url, init = {}) => {
  const path = new URL(url).pathname
  const headers = init.headers ?? {}
  const request = { url: path, method: init.method ?? 'GET', headers, body: init.body ? JSON.parse(init.body) : undefined }
  requests.push(request)
  if (headers.authorization !== 'Bearer test-token') return { status: 401, ok: false, headers: {}, text: 'unauthorized' }
  if (path === '/health') return { status: 200, ok: true, text:'OK' }
  if (path === '/all/v1/models') return { status: 200, ok: true, headers: {}, text: JSON.stringify({ data: models }) }
  if (path === '/all/v1/messages') {
    if (init.signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    return { status: 200, ok: true, headers: {}, text: JSON.stringify({ id: 'msg_1', type: 'message', role: 'assistant', content: [{ type: 'text', text: 'ok' }], model: request.body.model, stop_reason: 'end_turn', usage: { input_tokens: 4, output_tokens: 2 } }) }
  }
  return { status: 404, ok: false, headers: {}, text: 'not found' }
} } }
const connection = await adapter.getConnection(engine, base)

{
  const discovery = await adapter.discoverModels(engine, connection)
  assert.equal(discovery.models[0].displayName, 'Codex with Pool')
  assert.deepEqual(discovery.models.map(x => x.name ?? x.id), models.map(x => x.id))
  assert.ok(requests.some(r => r.url === '/all/v1/models'))

  const body = { model: 'codex:pool', system: 'Keep system prompt', messages: [{ role: 'user', content: 'hello' }], tools: [{ name: 'lookup', description: 'look up', input_schema: { type: 'object' } }] }
  const prepared = await adapter.prepareRequest(engine, body, 'codex:pool', undefined, connection, discovery.models[0])
  assert.equal(prepared.url, `${base}/all/v1/messages`)
  assert.equal(prepared.init.headers.authorization, 'Bearer test-token')
  assert.equal(prepared.init.headers['anthropic-version'], '2023-06-01')
  const sent = JSON.parse(prepared.init.body)
  assert.equal(sent.router_effort, undefined)
  const tuned = await adapter.prepareRequest(engine, body, 'codex:pool', 'high', connection, discovery.models[0])
  assert.equal(JSON.parse(tuned.init.body).router_effort, 'high')
  await assert.rejects(adapter.prepareRequest(engine, body, 'codex:pool', 'max', connection, discovery.models[0]))
  assert.equal(sent.model, 'codex:pool')
  assert.equal(sent.system, body.system)
  assert.deepEqual(sent.messages, body.messages)
  assert.deepEqual(sent.tools, body.tools)
  const reply = await engine.http.fetch(prepared.url, prepared.init)
  assert.equal(reply.status, 200)
  assert.equal(requests.filter(r => r.url === '/all/v1/messages').length, 1, 'one chat turn makes one router request')

  const other = await adapter.prepareRequest(engine, { ...body, model: 'deepseek-v4' }, 'deepseek-v4', undefined, connection,
    discovery.models.find(x => (x.name ?? x.id) === 'deepseek-v4'))
  assert.equal(JSON.parse(other.init.body).model, 'deepseek-v4')
  assert.equal(JSON.parse(prepared.init.body).model, 'codex:pool')

  for (const request of requests) if (request.url.startsWith('/all/')) assert.equal(request.headers.authorization, 'Bearer test-token')
  assert.equal(requests.some(r => r.url.startsWith('http')), false, 'no external URL was contacted')

  const controller = new AbortController()
  const beforeAbort = requests.length
  controller.abort()
  await assert.rejects(engine.http.fetch(`${base}/all/v1/messages`, { method: 'POST', signal: controller.signal, headers: { authorization: 'Bearer test-token' }, body: JSON.stringify({ model: 'slow' }) }), /Aborted/)
  assert.equal(requests.length, beforeAbort + 1, 'aborted work is not retried')

  const unauthorizedEngine = { ...engine, fs: {read: async () => JSON.stringify({port:17843,gateway_token:'bad-token'})} }
  const unauthorized = await adapter.getConnection(unauthorizedEngine, base)
  assert.equal(await adapter.probe(engine, connection), true)
  assert.equal(await adapter.probe(unauthorizedEngine, unauthorized), false)
  assert.match((await adapter.discoverModels(unauthorizedEngine, unauthorized)).connectionIssue, /authentication/)
  assert.equal(prepared.init.redirect, 'manual')
  assert.equal(requests.filter(r => r.url === '/all/v1/messages').length, 2)
  const off = { ...engine, fs: {read: async () => JSON.stringify({port:17843,gateway_token:'test-token',ollama:false})} }
  const disabled = await adapter.discoverModels(off, await adapter.getConnection(off, '', 'ollama-local:'))
  assert.deepEqual([disabled.models, disabled.complete], [[], true])
  const local = { env: engine.env, fs: engine.fs, http: { fetch: async (url, init) => {
    if (url.endsWith('/api/show')) return {ok:true, text:JSON.stringify({thinking:{values:[true,false]}})}
    assert.equal(url, 'http://127.0.0.1:11434/api/tags')
    assert.equal(init.headers.authorization, undefined)
    assert.equal(init.redirect, 'manual')
    return {status:200, ok:true, text: JSON.stringify({models:[{name:'fixture:local'}, {name:'hidden:cloud'}, {name:'hidden',remote_host:'cloud'}]})}
  } } }
  const id = 'ollama-local:fixture:local'
  const conn = await adapter.getConnection(local, '', id)
  assert.deepEqual((await adapter.discoverModels(local, conn)).models.map(m => m.name), [id])
  const localRequest = await adapter.prepareRequest(local, body, id, 'off', conn)
  assert.equal(JSON.parse(localRequest.init.body).thinking.type, 'disabled')
  assert.equal(localRequest.url, 'http://127.0.0.1:11434/v1/messages')
  assert.equal(localRequest.init.headers.authorization, undefined)
  assert.equal(JSON.parse(localRequest.init.body).model, 'fixture:local')
  await assert.rejects(adapter.prepareRequest(local, body, id, undefined, connection))
  console.log('Router and Ollama adapter tests passed')
}
await rm(temp, { recursive: true, force: true })
