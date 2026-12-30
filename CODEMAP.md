# Code map

**Purpose:** macOS menu bar app with a local gateway and a Claude Code plugin. It routes Claude Code and Claude Desktop requests to Claude, Codex, CodexPool, DeepSeek or Ollama.

## Run, test, build

- Build the app (runs all router tests first): `bash install.command`
- Keep macOS permissions across builds, once per Mac: `bash app/make_signing_cert.sh`
- One router test file: `cd router && python3 -m unittest -q test_ollama`
- All router tests: `cd router && python3 -m unittest -q`
- App type check: `xcrun swiftc -swift-version 5 -typecheck app/*.swift`
- Plugin, in `plugin/`: `npm ci`, `npm run validate`, `npm test` (build, `test-routing`, `test-ui`), `npm run test:cli` (needs the `claude` CLI), `npm run typecheck`
- Install the bundled plugin: `python3 "Claude Multi Router.app/Contents/Resources/router.py" install-plugin`, then `/reload-plugins`

## Layout

- `router/router.py`: gateway server (`serve`), CLI commands (`stats`, `install-plugin`), configuration, model catalog, accounts, usage statistics
- `router/sessions.py`: open Codex threads (`Thread`) and `claude -p` processes (`ClaudeThread`), one per chat
- `router/cache_guard.py`: `CacheGuard`, stops a chat after repeated cache misses
- `router/ollama.py`: Ollama status, load, unload, start and stop (`127.0.0.1:11434`)
- `router/isolated_home.py`: temporary home directory for tests (imported only by `test_*.py`)
- `router/test_*.py`: tests, named after the area they cover
- `app/main.swift`: `RouterApp`, menu bar item, window, gateway process, quit confirmation
- `app/UsagePanel.swift`: `UsageOverview`, the service cards and the Ollama card
- `app/ModelSettings.swift`, `app/OllamaSettings.swift`: "Select models" window and its Ollama section
- `app/Design.swift`: shared labels, cards, meters and the app icon
- `app/Login.swift`: `RouterLogin`, start at login
- `app/make_signing_cert.sh`: creates the local signing certificate
- `plugin/hooks/register.tsx`: plugin entry point, commands and bar
- `plugin/hooks/hooks.json`: plugin manifest, loads `./register.tsx`
- `plugin/hooks/execution.ts`: routes each request, subagent and compaction
- `plugin/hooks/gateway.ts`: connections to the gateway and to Ollama, usage reports
- `plugin/hooks/cache.ts`: removes the changing billing header for Ollama, detects cache misses
- `plugin/hooks/webfetch.ts`: web fetch input type
- `plugin/hooks/{ui,menu}.tsx`, `plugin/hooks/fit.ts`, `plugin/hooks/graphics.ts`: bar, picker, width fitting, graphics
- `plugin/hooks/{settings,runtime,catalog,discovery,models,route}.ts`: preferences, chat state, model lists, reply checks
- `plugin/scripts/build.mjs`: build, `--check` (type check), `--validate`
- `plugin/scripts/test-routing.mjs`, `test-ui.mjs`, `test-cli.mjs`: plugin tests (`test-cli` needs `claude`)
- `.github/workflows/ci.yml`: jobs `app` and `plugin` on macOS

## Key flows

- App start: `RouterApp` → `router.py serve` on `127.0.0.1:17843` → `plugin.json` with port and token
- Plugin request: `executionStep` → `executionFetch` → gateway path `/all/v1/messages` → `codex`, `claude_request`, `hybrid`, `pool_request` or DeepSeek
- Ollama request: plugin → `127.0.0.1:11434` → `reportOllama` → `POST /ollama/usage` → `_record_usage`
- Window: `router.py stats` → `UsageOverview`

## Conventions and gotchas

- State lives in `~/Library/Application Support/Claude Multi Router/`, outside the repository. `local.json` there overrides paths.
- Keep personal data, keys and machine paths out of the repository.
- The code has no comments. UI text, docs and commits are in English.
- After a plugin change, raise the version in `package.json`, `package-lock.json` and `.claude-plugin/plugin.json`.
- A new shipped router module needs an entry in the `cp` line of `install.command` (line 35). Test-only modules do not.
- The chat prefix must stay identical between requests, or the provider cache misses.
- `HTTPServer` looks up the host name on start, which can take many seconds on CI. Test servers use `TCPServer`.

**Last updated:** 2026-12-30, based on `24f4f39`
