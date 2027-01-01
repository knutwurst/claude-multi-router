import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { cp, readFile, mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { gunzipSync } from 'node:zlib'

const home = await mkdtemp(join(tmpdir(), 'router-cli-'))
const requests = []
const kept = []
const reports = []
const events = []
const routes = () => requests.map(request => request.provider)
const server = createServer(async (req, res) => {
  const chunks = []
  for await (const chunk of req) chunks.push(chunk)

  if (req.url === '/api/show') return res.end(JSON.stringify({thinking:{values:[true,false]}}))
  if (req.url === '/api/tags') {
    assert.equal(req.headers.authorization, undefined)
    return res.end(JSON.stringify({models:[{name:'fixture:local'}]}))
  }
  if (req.url === '/health') return res.end('OK')
  if (req.url === '/all/v1/models') {
    assert.equal(req.headers.authorization, 'Bearer fixture-router')
    return res.end(JSON.stringify({data: [{id: 'opaque:1', display_name: 'Fixture Pool', reasoning_efforts: ['low','medium','high']}]}))
  }
  if (req.url === '/ollama/usage') {
    assert.equal(req.headers.authorization, 'Bearer fixture-router')
    reports.push(JSON.parse(Buffer.concat(chunks)))
    return res.end('{}')
  }
  if (req.url === '/api/generate') {
    kept.push(JSON.parse(Buffer.concat(chunks)))
    return res.end('{}')
  }
  if (!req.url.split('?')[0].endsWith('/v1/messages')) return res.writeHead(404).end('{}')
  const bytes = Buffer.concat(chunks)
  const body = JSON.parse(req.headers['content-encoding'] === 'gzip' ? gunzipSync(bytes) : bytes)
  const native = req.url.startsWith('/native/')
  requests.push({ provider: native ? 'Claude' : body.model, body })
  if (req.url === '/v1/messages') {
    assert.equal(req.headers.authorization, undefined)
    assert.equal(req.headers['x-api-key'], undefined)
    assert.equal(body.model, 'fixture:local')
  } else if (!native && new URL(req.url, 'http://localhost').search) {
    assert.equal(req.headers.authorization, 'Bearer fixture-router')
  } else if (!native) {
    assert.equal(req.url, '/all/v1/messages')
    assert.equal(req.headers['anthropic-version'], '2023-06-01')
    assert.equal(body.metadata, undefined)
    assert.equal(req.headers['x-api-key'], undefined)
    assert.equal(req.headers.authorization, 'Bearer fixture-router')
    assert.equal(body.thread, undefined)
  }
  const last = body.messages.findLast(message => message.role === 'user')?.content
  const prompt = JSON.stringify(last)
  if (prompt.includes('reject-request')) return res.writeHead(429, {'content-type':'application/json'}).end(JSON.stringify({type:'error',error:{type:'rate_limit_error',message:'fixture'}}))
  if (prompt.includes('redirect-request')) return res.writeHead(307, {location:'/native/v1/messages'}).end()
  let tool
  if (prompt?.includes('delegate-once')) {
    const child = prompt.includes('delegate-once-search') ? 'search-once' : 'child'
    tool = { name: 'Agent', input: { subagent_type: 'general-purpose', description: 'Test', prompt: child, run_in_background: false } }
  }
  const worker = last === 'child' || Array.isArray(last) && last.some(block => block.text === 'child')
  const block = tool ? { type: 'tool_use', id: 'toolu_test_' + requests.length, name: tool.name, input: {} } : { type: 'text', text: '' }
  const delta = tool
    ? { type: 'input_json_delta', partial_json: JSON.stringify(tool.input) }
    : { type: 'text_delta', text: worker ? 'worker-ok' : 'ok' }
  res.writeHead(200, { 'content-type': 'text/event-stream' })
  const send = (type, data = {}) => res.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...data })}\n\n`)
  send('message_start', { message: { id: 'msg_' + requests.length, type: 'message', role: 'assistant', model: body.model,
    content: [], usage: { input_tokens: req.url === '/v1/messages' ? 10000 + requests.length : 10, output_tokens: 0 } } })
  let index = 0
  function content(content_block, delta) {
    send('content_block_start', { index, content_block })
    if (delta) send('content_block_delta', { index, delta })
    send('content_block_stop', { index })
    index++
  }
  if (prompt.includes('interrupt-request')) {
    res.flushHeaders()
    setTimeout(() => res.destroy(), 30)
    return
  }
  content(block, delta)
  send('message_delta', { delta: { stop_reason: tool ? 'tool_use' : 'end_turn' }, usage: { output_tokens: 1 } })
  send('message_stop')
  res.end()
})

async function chat(prompts, resume, desktop, routed, plugin = true) {
  const url = 'http://127.0.0.1:' + server.address().port
  const child = spawn('claude', ['-p', ...(plugin ? ['--plugin-dir', join(home, 'plugin')] : []), '--verbose', '--strict-mcp-config',
    '--setting-sources', 'user', '--input-format', 'stream-json', '--output-format', 'stream-json',
    '--tools', 'Agent', '--allowedTools', 'Agent',
    '--max-turns', '4', ...(resume ? ['--resume', resume] : [])], {
    cwd: home, timeout: 30000, stdio: ['pipe', 'pipe', 'inherit'],
    env: { PATH: process.env.PATH, HOME: home, CLAUDE_CONFIG_DIR: join(home, '.claude'), DISABLE_AUTOUPDATER: '1',
      CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: '1', CLAUDE_CODE_DISABLE_BACKGROUND_TASKS: '1',
      ...(desktop && { CLAUDE_CODE_ENTRYPOINT:'claude-desktop', CLAUDE_CODE_HOST_SESSION_ID:desktop, CLAUDE_CODE_TETHER_LIVE:'1' }),
      HTTPS_PROXY: url, HTTP_PROXY: url, NO_PROXY: 'localhost,127.0.0.1',
      ANTHROPIC_BASE_URL: url + (routed ? '/all' : '/native'),
      ...(routed ? { ANTHROPIC_AUTH_TOKEN: 'fixture-router', ANTHROPIC_MODEL: 'opaque:1' } : { ANTHROPIC_API_KEY: 'fixture' }) },
  })
  const done = once(child, 'close')
  const submit = text => child.stdin.write(JSON.stringify({ type: 'user', message: { role: 'user', content: text },
    session_id: '', parent_tool_use_id: null }) + '\n')
  let index = 0, session
  submit(prompts[index])
  try {
    for await (const line of createInterface({ input: child.stdout })) {
      const event = JSON.parse(line)
      events.push(line)
      if (event.type !== 'result') continue
      if (prompts[index].endsWith('-request')) {
        assert.ok(event.is_error || event.subtype !== 'success')
        index++
        child.stdin.end()
        continue
      }
      assert.equal(event.subtype, 'success', event.result)
      assert.ok(!event.is_error, event.result)
      if (prompts[index].startsWith('/')) console.log(event.result)
      if (!prompts[index].startsWith('/')) assert.equal(event.result, 'ok', prompts[index])
      session = event.session_id
      if (++index === prompts.length) child.stdin.end()
      else submit(prompts[index])
    }
    const code = (await done)[0]
    if (!prompts.at(-1).endsWith('-request')) assert.equal(code, 0)
    assert.equal(index, prompts.length)
    return session
  } finally {
    if (child.exitCode === null) child.kill()
    await done
  }
}

try {
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  await cp(resolve('dist/router'), join(home, 'plugin'), {recursive: true})
  const gateway = join(home, 'plugin/hooks/gateway.ts')
  const src = await readFile(gateway, 'utf8')
  assert.ok(src.includes('127.0.0.1:11434'))
  await writeFile(gateway, src.replaceAll('127.0.0.1:11434', '127.0.0.1:' + server.address().port))
  const dir = join(home, 'Library/Application Support/Claude Multi Router')
  await mkdir(dir, {recursive: true})
  await writeFile(join(dir, 'plugin.json'), JSON.stringify({port:server.address().port, gateway_token:'fixture-router'}))
  const session = await chat(['before','/router model opaque:1','/router full','/router effort high','after'])
  assert.deepEqual(routes(), ['Claude','opaque:1'])
  await chat(['separate'])
  await chat(['resume','delegate-once','/router subagent','delegate-once','/router off','native'], session)
  assert.deepEqual(routes(), ['Claude','opaque:1','opaque:1','opaque:1','opaque:1','opaque:1','opaque:1','Claude','opaque:1','Claude','Claude'])
  for (const i of [1,2,3,4,5,6,8]) assert.equal(requests[i].body.router_effort, 'high')
  for (const i of [0,7,9,10]) assert.equal(requests[i].body.router_effort, undefined)
  assert.ok(requests[6].body.messages.some(m => Array.isArray(m.content) && m.content.some(b => b.type === 'tool_result' && b.tool_use_id === 'toolu_test_5')))
  const desktop = 'local_' + crypto.randomUUID()
  await chat(['existing','/router model opaque:1','routed'], undefined, desktop)
  await chat(['new'], undefined, 'local_' + crypto.randomUUID())
  await chat(['continued','/router off','off'], undefined, desktop)
  assert.deepEqual(routes().slice(11), ['Claude','opaque:1','opaque:1','opaque:1','Claude'])
  const before = requests.length
  const older = await chat(['without-plugin'], undefined, undefined, false, false)
  await chat(['/router model opaque:1', '/router effort low', 'routed'])
  const inherited = await chat(['inherits'])
  assert.equal(requests.at(-1).body.router_effort, 'low')
  await chat(['older'], older)
  await chat(['/router off'])
  await chat(['keeps'], inherited)
  await chat(['starts-off'])
  assert.deepEqual(routes().slice(before), ['Claude', 'opaque:1', 'opaque:1', 'Claude', 'opaque:1', 'Claude'])
  for (const failure of ['reject-request', 'redirect-request', 'interrupt-request']) {
    const start = requests.length
    await chat(['/router model opaque:1', failure])
    assert.deepEqual(routes().slice(start), ['opaque:1'])
  }
  const start = requests.length
  await chat(['/router model opaque:1', 'plugin', '/router off', 'gateway', '/router subagent', 'delegate-once', '/router off', 'gateway again'], undefined, undefined, true)
  assert.ok(requests.length >= start + 6)
  assert.ok(routes().slice(start).every(route => route === 'opaque:1'))
  await chat(['/router ollama fixture:local', 'local-chat', '/router load', 'local-again', '/router unload fixture:local', '/router off', 'native'])
  assert.deepEqual(routes().slice(-3), ['fixture:local', 'fixture:local', 'Claude'])
  assert.deepEqual(kept, ['30m', '30m', '30m', 0].map(keep_alive => ({ model: 'fixture:local', keep_alive })))
  for (const { body } of requests.slice(-3, -1)) assert.ok(!JSON.stringify(body.system).includes('x-anthropic-billing-header'))
  assert.equal(events.filter(line => line.includes('Ollama did not reuse its cache')).length, 1)
  assert.deepEqual(reports.map(({ duration_ms, input, ...rest }) => rest), ['new', 'missed'].map(cache => ({ model: 'fixture:local', error: false, output: 1, cached: 0, cache })))
  assert.ok(reports.every(report => report.duration_ms >= 0 && report.input > 10000))
  await rm(join(dir, 'plugin.json'))
  await chat(['/router ollama fixture:local', 'without-router'])
  assert.equal(routes().at(-1), 'fixture:local')
  assert.equal(reports.length, 2)
  console.log('CLI routing OK, including simulated Desktop session IDs', routes())
} finally {
  server.close()
  await rm(home, {recursive: true, force:true})
}
