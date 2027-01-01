import assert from 'node:assert/strict'
import { rmSync } from 'node:fs'
import { mkdir, mkdtemp, readdir, readFile, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const temp = await mkdtemp(join(tmpdir(), 'router-hook-tests-'))
process.on('exit', () => rmSync(temp, { recursive: true, force: true }))
const dist = join(temp, 'hooks')

const compiled = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'),
  '--ignoreConfig', '--target', 'ES2022', '--module', 'ESNext', '--moduleResolution', 'Bundler', '--skipLibCheck',
  '--noCheck', '--outDir', dist, 'hooks/gateway.ts', 'hooks/execution.ts'], { cwd: root, encoding: 'utf8' })
if (compiled.error) throw compiled.error
if (compiled.status !== 0) throw new Error(compiled.stderr || 'TypeScript compilation failed')
for (const file of (await readdir(dist)).filter(name => name.endsWith('.js'))) {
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
{
  const { tagModels, modelNote } = await import(pathToFileURL(join(dist, 'catalog.js')).href)
  const [plain, free, odd] = tagModels(JSON.stringify({ data: [{ id: 'a' }, { id: 'b', free: true, request_cap: 256000, context: 1048576 }, { id: 'c', free: 'x', request_cap: -1, context: 'x' }] }), false)
  assert.deepEqual([plain.contextLength, plain.requestCap, plain.free, modelNote(plain)], [0, undefined, undefined, ''])
  assert.deepEqual([free.contextLength, free.requestCap, free.free], [1048576, 256000, true])
  assert.equal(modelNote(free), 'free, up to 256K per request, 1M context')
  assert.equal(modelNote(odd), '')
  const [eyes, text, unclear] = tagModels(JSON.stringify({ data: [{ id: 'a', vision: true }, { id: 'b', vision: false }, { id: 'c', vision: 'x' }] }), false)
  assert.deepEqual([eyes.vision, text.vision, unclear.vision], [true, false, undefined])
  assert.deepEqual([modelNote(eyes), modelNote(text), modelNote(unclear)], ['reads images', 'no images', ''])
}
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
  const local = value => ({ ...engine, fs: { read: async () => JSON.stringify({ ollama_base: value }) } })
  const model = 'ollama-local:fixture'
  const custom = await adapter.getConnection(local('http://127.0.0.1:11834'), '', model)
  assert.equal(custom.base, 'http://127.0.0.1:11834')
  for (const bad of ['https://example.test:11434', 'http://127.0.0.1:65536', 'http://127.0.0.1:11434/extra'])
    await assert.rejects(adapter.getConnection(local(bad), '', model), /loopback host/)
}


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
  const longer = { ...body, messages: [...body.messages, { role: 'assistant', content: 'hi' }, { role: 'user', content: 'next' }] }
  for (const [target, link, known] of [[id, conn, undefined], ['codex:pool', connection, discovery.models[0]]]) {
    const [first, second] = await Promise.all([body, longer].map(async one => JSON.parse((await adapter.prepareRequest(target === id ? local : engine, one, target, undefined, link, known)).init.body)))
    assert.deepEqual(second.messages.slice(0, first.messages.length), first.messages, 'earlier messages stay unchanged, so the prompt cache holds')
    assert.deepEqual([second.system, second.tools], [first.system, first.tools])
    assert.deepEqual(Object.keys(second), Object.keys(first))
  }
  const system = id => [{ type: 'text', text: `x-anthropic-billing-header: cc_prompt_id=${id};` }, { type: 'text', text: 'Rules' }]
  const sentSystem = async (id, target, engineFor, link, known) => JSON.parse((await adapter.prepareRequest(engineFor, { ...body, system: system(id) }, target, undefined, link, known)).init.body).system
  assert.deepEqual(await sentSystem('a', id, local, conn), [{ type: 'text', text: 'Rules' }])
  assert.deepEqual(await sentSystem('b', id, local, conn), await sentSystem('a', id, local, conn))
  assert.deepEqual(await sentSystem('a', 'codex:pool', engine, connection, discovery.models[0]), system('a'))
  const { reloadedTokens } = await import(pathToFileURL(join(dist, 'cache.js')).href)
  const use = (input_tokens, cache_read_input_tokens) => ({ input_tokens, cache_read_input_tokens })
  assert.equal(reloadedTokens('chat', use(10000, 0)), 0)
  assert.equal(reloadedTokens('chat', use(500, 10000)), 0)
  assert.equal(reloadedTokens('chat', use(10900, 100)), 10400)
  assert.equal(reloadedTokens('other', use(12000, 0)), 0)
  assert.equal(reloadedTokens('chat', use(6000, 0)), 0)
  assert.equal(reloadedTokens('chat', null), 0)
  for (const [ollama_keep, keep_alive] of [[-1, -1], [90, '90m'], [undefined, '30m'], ['x', '30m']]) {
    let request
    const timed = { ...local, fs: { read: async () => JSON.stringify({ ollama_keep }) }, http: { fetch: async (url, init) => { request = [url, JSON.parse(init.body)]; return { status: 200, ok: true, text: '{}' } } } }
    await adapter.setLoaded(timed, conn, 'fixture:local')
    assert.deepEqual(request, ['http://127.0.0.1:11434/api/generate', { model: 'fixture:local', keep_alive }])
  }
  await assert.rejects(adapter.switchLoaded(local, 'missing', true), /installed Ollama model/)
  console.log('Router and Ollama adapter tests passed')
}

{
  const stub = join(temp, 'node_modules/claude-code')
  await mkdir(stub, { recursive: true })
  await writeFile(join(stub, 'package.json'), '{"type":"module","main":"index.js"}')
  await writeFile(join(stub, 'index.js'), `const states = new Map()
export const atom = (key, initial) => ({ key, initial })
export const read = async (_, one) => states.get(one) ?? one.initial
export const update = async (_, one, change) => { states.set(one, change(await read(_, one))) }
`)
  const { executionCompact, executionFetch, executionStep } = await import(pathToFileURL(join(dist, 'execution.js')).href)
  const history = [
    { role: 'user', content: [{ type: 'text', text: 'go' }] },
    { role: 'assistant', content: [{ type: 'tool_use', id: 'toolu_1', name: 'Bash', input: {} }] },
  ]
  const result = { role: 'user', content: [{ type: 'tool_result', tool_use_id: 'toolu_1', content: 'done' }] }
  const summary = { role: 'user', content: [{ type: 'text', text: 'Summarize' }] }
  const base = { model: 'claude-haiku-4-5', stream: true, system: 'Rules', tools: [{ name: 'Bash', input_schema: { type: 'object' } }] }

  async function rejected(id, value) {
    const logs = []
    const $ = { ...engine, ui: { log: text => logs.push(text) },
      store: { get: async key => key.startsWith('route:') ? { enabled: true, mode: 'full', model: 'codex:pool' } : undefined, set: async () => {} },
      session: { id: async () => id, model: async () => base.model, messages: async () => [] } }
    const signal = new AbortController().signal
    const next = Object.assign(async () => ({ value }), { origin: { plugin: 'engine' }, signal })
    const answers = []
    for (let turn = 0; turn < 2; turn++) {
      const step = executionStep($, { model: base.model, turnId: `turn-${id}-${turn}` }, Object.assign(async function* () {
        answers.push(await executionFetch($, { url: 'https://api.anthropic.com/v1/messages', init: { headers: {}, body: JSON.stringify({ ...base, messages: [summary] }) } }, next))
        return {}
      }, { signal }))
      while (!(await step.next()).done);
    }
    return { answers, logs }
  }
  const freeOnly = await rejected('free', { ok: false, status: 403, headers: { 'X-Router-Message': 'Free Only blocked this request: Vaaya does not list m as free.' } })
  assert.match(freeOnly.answers[0].deny, /Free Only blocked this request: Vaaya does not list m as free\./)
  assert.doesNotMatch(freeOnly.answers[0].deny, /authorization failed/)
  const paused = await rejected('paused', { ok: false, status: 429, headers: { 'x-router-message': 'Vaaya: slow. Try again in 30 seconds.' } })
  assert.match(paused.answers[0].deny, /HTTP 429\): Vaaya: slow\. Try again in 30 seconds\./)
  assert.match((await rejected('plain', { ok: false, status: 403, headers: {} })).answers[0].deny, /authorization failed/)
  const switched = await rejected('switched', { ok: true, status: 200, headers: { 'X-Router-Provider': 'kilo', 'X-Router-Model': 'kilo-auto/free' } })
  assert.equal(switched.logs.filter(text => text === 'Router failover: this chat continues with kilo-auto/free (kilo).').length, 1, 'a switch is announced once')
  const account = await rejected('account', { ok: true, status: 200, headers: { 'X-Router-Account': 'Abo 2' } })
  assert.equal(account.logs.filter(text => text === 'Router failover: this chat continues with account Abo 2.').length, 1)
  console.log('Provider message tests passed')

  async function during(id, triggers, requestsToSend) {
    const logs = [], sent = []
    const $ = { ...engine, ui: { log: text => logs.push(text) },
      store: { get: async key => key.startsWith('route:') ? { enabled: true, mode: 'full', model: 'codex:pool' } : undefined, set: async () => {} },
      session: { id: async () => id, model: async () => base.model, messages: async () => history } }
    const signal = new AbortController().signal
    const next = Object.assign(async e => { sent.push(JSON.parse(e.init.body)); return { value: { ok: true, status: 200, headers: {} } } },
      { origin: { plugin: 'engine' }, signal })
    const answers = []
    const step = executionStep($, { model: base.model, turnId: 'turn-' + id }, Object.assign(async function* () {
      const finish = [], running = []
      for (const trigger of triggers) {
        await new Promise(started => running.push(executionCompact($, { trigger, messages: [] },
          () => new Promise(done => { finish.push(() => done({ messages: [] })); started() }))))
      }
      for (const request of requestsToSend) {
        if (request === 'finish-first') { finish.shift()(); await running.shift(); continue }
        answers.push(await executionFetch($, { url: 'https://api.anthropic.com/v1/messages', init: { headers: {}, body: JSON.stringify({ ...base, ...request }) } }, next))
      }
      for (const done of finish) done()
      await Promise.all(running)
      return {}
    }, { signal }))
    while (!(await step.next()).done);
    return { answers, sent, logs }
  }

  const compact = { messages: [...history, result, summary] }
  const resume = { thread: { type: 'continue' }, messages: [result] }
  for (const [id, order] of [['a', [compact, resume]], ['b', [resume, compact]]]) {
    const { answers, sent, logs } = await during(id, ['precompute'], order)
    assert.deepEqual(answers.map(one => one.deny), [undefined, undefined], 'a step goes on while Claude Code prepares a compaction')
    assert.deepEqual(sent[order.indexOf(resume)].messages, [...history, result])
    assert.deepEqual(logs, [])
  }
  const blocked = await during('c', ['auto'], [resume])
  assert.match(blocked.answers[0].deny, /continuation is not supported/)
  const replaced = await during('d', ['precompute', 'auto'], ['finish-first', compact, { messages: [summary] }])
  assert.deepEqual(replaced.answers.map(one => one.deny), [undefined, undefined], 'a finished precompute does not end the compaction after it')
  console.log('Compaction routing tests passed')
}
