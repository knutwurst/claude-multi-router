<h1 align="center">Claude Multi Router</h1>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/popup-dark.png">
    <img src="docs/images/popup-light.png" alt="The Router popup with usage and limits for Claude, Codex, Codex Pool, DeepSeek, Kilo and Ollama" width="760">
  </picture>
</p>

<p align="center">
  Use Codex, DeepSeek, Kimi, Ollama, Claude and other API models in Claude Code and Claude Desktop, controlled from the menu bar of your Mac.
</p>

<p align="center">
  <img src="https://img.shields.io/github/v/release/knutwurst/claude-multi-router?style=for-the-badge&label=release&color=22c55e" alt="Latest release">
  <img src="https://img.shields.io/github/downloads/knutwurst/claude-multi-router/total?style=for-the-badge&color=22c55e" alt="Downloads">
  <img src="https://img.shields.io/badge/macOS-13%2B-22c55e?style=for-the-badge&logo=apple&logoColor=white" alt="macOS 13 or newer">
  <img src="https://img.shields.io/badge/Mac-Apple%20silicon%20%7C%20Intel-3a3a3a?style=for-the-badge" alt="Apple silicon and Intel">
  <img src="https://img.shields.io/github/license/knutwurst/claude-multi-router?style=for-the-badge&color=3a3a3a" alt="License">
</p>

<p align="center">
  <a href="https://github.com/knutwurst/claude-multi-router/releases/latest">
    <img src="https://img.shields.io/badge/Download-latest%20release-22c55e?style=for-the-badge&logo=github&logoColor=white" alt="Download the latest release" height="42">
  </a>
</p>

<p align="center">
  If you like what I do, you can buy me a coffee*: <br>
  <a href="https://ko-fi.com/knutwurst"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-on%20Ko--fi-00BFA5?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Support me on Ko-fi" width="380"></a><br>
  <sub>*Any amount helps, even a small one. Your support shows me that people use this project and motivates me to keep developing it.</sub>
</p>

---

## What it does

The Router runs a small gateway on your Mac. Claude Code sends its requests there, and the gateway passes them to the service you picked. You keep your usual Claude Code tools and permissions, and choose a model for each chat with `/router`.

- Codex and Claude Code run through your own logins. DeepSeek and Kimi use your API keys, Ollama runs on your Mac.
- You can connect NVIDIA NIM, OrcaRouter, OpenRouter, Munito AI, Vaaya, Kilo AI Gateway, TokenRouter and your own OpenAI- or Anthropic-compatible services, free or paid.
- The menu bar popup shows tokens, errors, cache share and the 5-hour and 7-day limits.
- You can add several Claude and Codex accounts and switch between them on the card.
- If a service charges a long chat again instead of using its cache, the card turns red. After two misses in a row the Router stops the next request.
- It starts and stops Ollama, loads models and frees their memory.
- You choose which models show up in the list.
- You pick the cards you want to see and drag them into your order.
- Claude Desktop can use the same models in Third-party mode.

## Screenshots

The plugin adds this bar above the prompt in Claude Desktop's Code tab. You pick the service, the model and the reasoning effort, and choose who uses it: nobody, only subagents or the whole chat. The star saves a model as a favorite.

<p align="center">
  <img src="docs/images/plugin-bar-desktop.png" alt="The Router bar in Claude Desktop with service, model, effort, favorites and the switch Off, Sub, On" width="778">
</p>

The accounts and numbers in the pictures below are made up.

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/images/plugin-menu-terminal.png" width="420" alt="The Router model list in Claude Code in the terminal"><br><sub>The model list in the terminal</sub></td>
    <td align="center" width="50%"><img src="docs/images/third-party-models.png" width="420" alt="Illustration of the model names in Third-party mode"><br><sub>Model names in Third-party mode (illustration, not a screenshot of Claude Desktop)</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/images/window-dark.png" width="420" alt="The Router as a separate window"><br><sub>Detached as a window</sub></td>
    <td align="center" width="50%"><img src="docs/images/select-models-dark.png" width="420" alt="List of services and models with checkboxes"><br><sub>Choosing the models</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/images/settings-general-dark.png" width="420" alt="General settings"><br><sub>Settings</sub></td>
    <td align="center" width="50%"><img src="docs/images/settings-codex-dark.png" width="420" alt="Codex settings with paths"><br><sub>Paths for each service</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/images/local-models-dark.png" width="420" alt="Ollama models with Load and Unload buttons"><br><sub>Local models</sub></td>
    <td align="center" width="50%"><img src="docs/images/settings-pool-dark.png" width="420" alt="Codex Pool settings"><br><sub>Codex Pool settings</sub></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><img src="docs/images/settings-api-dark.png" width="420" alt="API Providers settings for OpenRouter with Free Only, accounts and the shortened key"><br><sub>API Providers with Free Only and several accounts</sub></td>
  </tr>
</table>

## Installation

1. Download `Claude-Multi-Router-<version>.zip` from the [latest release](https://github.com/knutwurst/claude-multi-router/releases/latest), unpack it and move the app to your Applications folder.
2. Open the app. I don't have an Apple Developer ID, so macOS blocks the first start. Go to System Settings > Privacy & Security, scroll down and choose **Open Anyway**.
3. Click the icon in the menu bar, open Settings with the gear and choose **Install plugin**.
4. Restart open Claude Code sessions or run `/reload-plugins`. Then type `/router` and pick a model.

You need macOS 13 or newer and Python 3.9 or newer. If Python is missing, run `xcode-select --install`. Add the services you want to use:

| Service | What you need |
|---|---|
| Codex | The Codex CLI or the ChatGPT app, signed in |
| Claude Code | The `claude` CLI with a Pro, Max, Team or Enterprise login |
| DeepSeek | An API key, saved under Settings > DeepSeek |
| Kimi | An API key from platform.kimi.ai, saved under Settings > Kimi |
| Other API services | An API key, saved under Settings > API Providers |
| Ollama | The Ollama app |
| Codex Pool | CodexPool, see below |

GitHub Actions builds each release from the tagged source, and the release notes list the SHA-256 of the zip. Compare it with `shasum -a 256 Claude-Multi-Router-<version>.zip`.

### Codex Pool

The app has a card called **Codex Pool**. It needs CodexPool, an extra tool of mine that is not public. Without that tool, the Router hides the card and leaves the pool models out of the list. You can use all other services.

## Plugin mode or Third-party mode

The switch in the app changes the Claude Desktop profile. In Plugin mode, Claude Desktop stays as you know it. In Third-party mode, it runs as its third-party version. The gateway runs in both modes while the app is open.

| | Plugin mode | Third-party mode |
|---|---|---|
| Claude Desktop | Your usual profile, projects and chats | A separate gateway profile |
| Model choice | `/router` in a Code chat or terminal session | Claude Desktop's own model picker |
| Plugin | Works. `/router off` returns to your Claude login. | Works if you installed it in the active Claude Code profile. `/router off` returns to the model in Claude's picker. |
| Without the plugin | Claude only | Models from the app's list |

Use Plugin mode with the plugin for daily work. Use Third-party mode if you want Claude Desktop itself to run on other models. Restart Claude Desktop after you change the mode.

Use the switch at the top of the app window to change the mode. A click on the menu bar icon opens the Router as a popup. It closes when you click somewhere else or press Escape, and the Router keeps running. The window button next to the gear opens it as a separate window that stays open until you choose **Close**. With the Dock icon turned on, the Router always opens as a window. **Stop and Quit** stops it. The app asks first and tells you if requests are still running.

While the Router handles a request, blue lights run through the menu bar icon and a green ring pulses around the card of the service. Point at the icon or the card to see the model. Services that work at the same time light up together. The light stays on for four seconds after a request, so it does not flicker while a chat runs its tools. If a chat is working and neither of them moves, its requests do not go through the Router. In Plugin mode this is normal for Claude models. The plugin sends Ollama requests to Ollama itself, so the Ollama card lights up for a moment at the end of an answer. With **Reduce motion** turned on in macOS, the blue light and the green ring stand still.

I tested both plugin cases with the Claude Code CLI and local test servers. I have not tested the plugin inside a running Claude Desktop in Third-party mode.

## API Providers

Open Settings > **API Providers**, pick a service and choose **Add key**. The Router stores these keys in the macOS Keychain. **Change key** replaces the saved key of the account in use, and the same row shows the start and the end of the key as it is stored. It warns you if another service has the same key. **Remove account** deletes the account and its key from your Mac. Turn off **Use ...** at the top of a service to hide its models and its card while the key stays saved. The DeepSeek and Kimi pages have the same switch. They call the first key "Default" until you rename it. You can save several accounts for a service, for example two subscriptions, and select the one to use. A new account does not replace the one in use. The **Account** menu also lets you rename an account, change its key or remove it without selecting it. The Router stays with that account unless you turn on **Switch accounts at a limit**.

**Add provider** connects any other service with an OpenAI-compatible or Anthropic-compatible HTTPS API. Enter its address and choose whether you allow paid requests. The Router loads the model list from the service. Enter model IDs yourself if the service has no list.

Some services offer a model through Chat Completions only. If the Messages API of an API provider rejects the model or does not exist, the Router repeats the request through Chat Completions and uses it for that model until you restart the app. DeepSeek and Kimi use their Messages API without this fallback.

### Free Only

Free Only is on for a new provider. The Router then sends a request only if it has proof that the model is free, and it refuses tools that run on the provider's servers. Turn Free Only off to use paid models.

| Service | Proof the Router accepts |
|---|---|
| OrcaRouter, OpenRouter, Vaaya, Kilo AI Gateway, your own services | The service lists the model with a price of 0. Kilo must also mark it as free. |
| Munito AI | You confirm that the account has no balance and no billing |
| NVIDIA NIM, TokenRouter | None. Turn Free Only off to use them. |

The Router reuses a price check for up to an hour and cannot see your billing settings. A price change or an account option such as "Keep going on credit" at Vaaya can still cost you money. Set a spending limit at the service if it offers one.

### Free limits

I checked these limits on 2027-01-01. Services change them, so follow the links for the current values.

| Service | Free limits |
|---|---|
| [OrcaRouter](https://docs.orcarouter.ai/routing/free-models) | 50 requests per day and 10 per minute for the default model. A single free request can hold about 20,000 tokens (measured), less than a normal Claude Code chat needs |
| [OpenRouter](https://openrouter.ai/docs/api/reference/limits) | 50 requests per day, or 1,000 after you buy credits, and 20 per minute |
| [Munito AI](https://docs.munito.ai/rate-limits) | 1,000,000 tokens per day, 250,000 input tokens, 2,000 output tokens and 2.5 requests per minute, 256,000 tokens per request |
| [Vaaya](https://vaaya.ai/free-llm-api) | 200,000 tokens per day, 30 requests per minute, 512 KB per request, 8,192 output tokens |
| [Kilo AI Gateway](https://github.com/Kilo-Org/cloud/blob/main/packages/web-shared/src/lib/vercel-firewall-rules.json) | 300 requests per hour and account for all free models together. Kilo's docs give no number, I took it from their source code on 2027-01-02. |
| NVIDIA NIM, TokenRouter | No fixed numbers in the Router |

The cards show what the service reports. If it reports nothing, they show the documented limit. If the Router counted the use itself, requests from other programs with the same key are missing. The tooltip of the card names the source. **Refresh** asks each service that offers its numbers. Vaaya names the rest only when it refuses a request. Point at a card to see the source, the largest free request and the context window of the model. A model can have a context of a million tokens while the free plan accepts a fraction of it per request.

After a service refuses a request because of a limit, the Router pauses that model for the account in use until the reset time. Select another account to continue at once. Each account has its own counts. Two keys of the same account still share the limit at the service.

You can save several accounts for each API service, including DeepSeek and Kimi. **Switch accounts at a limit** needs at least two of them. It is off by default. DeepSeek and Kimi also switch when the balance is empty (HTTP 402). If you turn it on, the Router continues the chat with the next account after HTTP 429 and keeps the chat there. New chats start with the selected account. The next account may bill the whole chat as new input once, because it can lack the cache. Free Only checks each account and skips one without proof. With Free Only off, a switch can move a chat from a free account to a paid one.

The switch also works with free accounts. Check the terms first. On 2027-01-01, [OpenRouter](https://openrouter.ai/terms), [Vaaya](https://vaaya.ai/terms) and [TokenRouter](https://www.tokenrouter.com/docs/terms-of-use/) prohibited extra accounts to get around limits, [Kilo](https://kilo.ai/terms) allowed one account per person or company, and [Munito](https://legal.munito.ai/terms) prohibited bypassing usage limits. A service can block your accounts.

### Overloaded models

If a model is overloaded, the Router asks again for almost three minutes, with pauses that grow from 1 to 10 seconds. That makes up to 20 attempts. A failed attempt can count as a request, so services with a request limit (Kilo, OpenRouter and OrcaRouter) get up to eight attempts with pauses of up to 40 seconds.

The Router repeats a request in the same way if the connection breaks or the answer ends before its first content. If a service stays silent for 100 seconds, the Router asks once more. The chat waits during that time. Cancel the message to stop the attempts. The Router does not repeat a request after a used up limit. For Kilo, the chat shows when the hourly limit should reset. Kilo counts requests, so shorter messages do not help. With a **Fallback order** in use, it switches to the next model at once.

### Failover

Failover is off by default. If you turn it on and choose a **Fallback order**, the Router continues with the next model when a service answers with HTTP 429 or 503. The chat stays with that model so its cache keeps working, and the plugin names the new model in the chat. A Free Only chat uses fallbacks with Free Only as well.

A fallback sends the whole chat to another company. Free services can store prompts and train on them, so read their terms before you send confidential code.

## Choose the models in the list

Open **Settings > General** and click **Select models**. Clear the checkbox of a service or a single model and save. Disabled entries disappear from the plugin picker and from Third-party mode, and the gateway rejects requests for them. For example, leave only **Codex** checked to hide Claude and DeepSeek.

Keep at least one Third-party model enabled. **Ollama** controls the local Ollama models that the plugin adds. In Third-party mode, restart Claude Desktop to load the new list.

## Switch between services

The effort menu shows the levels that the service lists for the selected model. Some models only offer Off and On. If a service lists no levels for a model, the menu only shows Default. Vaaya lists none, so I measured the levels of its free chat models. With a level, the Router uses Vaaya's Chat Completions API, because its Messages API ignores the level.

The plugin remembers the last model and reasoning effort for each service. When you switch back to a service, in the same chat or a new one, you get that choice again.

A new chat starts with the last setting you chose in any chat, including the mode. Chats you already use keep their own setting.

## Keep the plugin up to date

The app and the plugin carry the same version number. The Router compares the plugin in Claude Code with the one in the app. If they differ or the plugin is missing, a hint with a button appears above the cards. Click it to install the plugin again. A message then reminds you to run `/reload-plugins` in open sessions. In Third-party mode, the hint for a missing plugin stays hidden, because that mode works without it.

## Images

Many free models read text only. The `/router` menu marks models with "reads images" or "no images" if the service reports it, and **Select models** in the settings shows "No images" too. If you send an image to a text-only model, the Router stops the request and names models that can read it. `kilo-auto/free` and `openrouter/free` at Kilo pick a model at random, so the Router sends requests with images to a free Kilo model that reads them.

## Arrange the cards

The app shows a card for each service you can use: Claude and Codex after sign-in, DeepSeek, Kimi and the other API services with an API key, Ollama and Codex Pool once you install them. Click the pencil at the top to edit the cards: the red minus hides a card, the green plus shows a hidden one. Click **Done** when you finish. A card you turn on stays visible without a login or key. **Show available services only** returns to the automatic choice.

Drag a card to move it, or right-click it and choose **Move back**, **Move forward** or **Hide**. The small gear next to the title and **Edit settings** in the same menu open the settings of that service. Hiding a card changes the dashboard only. To turn off a service, use the switch in its settings or **Select models**.

Drag the left or right edge of the popup or window to change its width. The cards arrange themselves in one, two, three or more columns, and the app remembers your choice.

## Load local models

In Settings, open **Ollama** and choose **Manage models** to load a model before you need it, or to unload it and free its memory. **Keep loaded** sets how long a model stays in memory after an answer: 30 minutes by default, any time up to 7 days, or until you unload it. A new time also applies to models that are loaded now. Loading a model does not read a chat in advance, so the first message of a chat still takes its full time.

The Router starts Ollama for you. If Ollama is not running, its card shows **Not reachable** and a **Start Ollama** button. The Router opens the Ollama app if it finds one in your Applications folder. Without the app, or with a custom executable, model folder or address, it runs `ollama serve` in the background. **Stop Ollama** on the card quits the app or ends that server.

Check **Start and stop Ollama with the Router** under **Manage models** to do both without a click. When you quit the Router, it leaves an Ollama app that you opened yourself running. The Router uses the model folder from your Ollama settings. If that folder is on a drive that is not connected, the Router does not start Ollama. With the automatic start, it tries again every 30 seconds for about 10 minutes.

## Local settings

The app keeps your data in `~/Library/Application Support/Claude Multi Router`, outside this repository:

| File | Content |
|---|---|
| `config.json` | First API key of DeepSeek and Kimi (further keys are in the Keychain), gateway token, model and card selection, usage counters |
| `plugin.json` | Port, gateway token and the Ollama switch for the plugin |
| `limits.json` | Request counts and pauses of the API providers |
| `local.json` | Optional paths that you create yourself |
| `original/` | Claude Desktop configuration saved before the first mode change |

The app limits these files to your user account. Do not share them. Keys from **API Providers** are in the macOS Keychain under "Claude Multi Router". Programs that run under your user account can read them there.

If you run Claude with custom profile folders, create `local.json` and restart the app. Use absolute paths and leave out the keys you do not need:

```json
{
  "desktop_dir": "/path/to/desktop-profile",
  "gateway_dir": "/path/to/desktop-profile-3p",
  "claude_config_dir": "/path/to/claude-code-profile"
}
```

By default, the app uses Claude Desktop's folders in `~/Library/Application Support` and the Claude Code profile in `~/.claude`. You can move the whole data folder with the `CLAUDE_MULTI_ROUTER_HOME` environment variable.

## Router Settings

Open Settings from the gear or press Command-comma. Each provider page shows the current path or address. Enter an override or choose a file or folder, then select **Save changes**. Choose **Use automatic** to clear an override. Separate Codex and Claude Code accounts keep their own profiles. The Router creates isolated temporary working folders under the selected root.

DeepSeek and Kimi use HTTPS APIs. Save a separate key after selecting a custom address. Use a loopback address for Ollama. Stop Router-managed Ollama before changing its executable, model folder or address. If you installed an earlier version of the Claude Code plugin, install the bundled update from General and run `/reload-plugins` before using a custom Ollama address in Claude Code.

The eraser next to "Usage since" resets the usage totals and starts a new counting period. It keeps recent request history and provider limits. Account changes and provider limit resets do not reset these totals.

## Workflow rules for external models

To share rules with Codex, DeepSeek, Kimi, the API providers and Codex Pool workers, set `external_rules_file` in the Router's `local.json` to the absolute path of your `CLAUDE.md`. Add one pair of markers on their own lines:

```markdown
<!-- router:external-rules -->
Work on the default branch. Create a branch or worktree only when I ask.
<!-- /router:external-rules -->
```

The Router reads the marked section for each matching request. A missing file or an invalid marker pair adds no rules. Put only text you want those providers to receive inside the markers. This setting does not remove anything Claude Code already sends as request context. Claude Code still applies its local tool permissions.

## Usage and privacy

The dashboard counts requests, errors and tokens per service. "Unconfirmed" means that the reply contained no model ID. Limits come from the last CLI response and can be out of date. The app stores metadata for the last 100 requests and no chat text.

The gateway listens on `127.0.0.1` and requires its token. It sends your prompt, chat history and tool results to the service you choose.

The Router keeps Codex chats open in memory and sends only the new messages, so Codex can serve the earlier part from its prompt cache. The first request of a chat costs the full input. The same applies after you switch the model, service or account, edit earlier messages, compact the chat, restart the Router or pause for more than an hour. The app shows the cached share per service and for the latest request. DeepSeek and Claude chats use the cache the same way.

The Router checks each follow-up request that arrives within five minutes. If a service charges the earlier chat again, its card turns red and counts the miss. After two misses in a row of 20,000 tokens or more, the Router stops the next request with an error. Send the message again to continue anyway. Ollama runs on your Mac without token costs, so the Router does not check it.

The Claude and Codex cards show the 5-hour and 7-day limits and refresh them every minute while the window is open. The menu on each card picks the account the Router uses. "Add account" opens the sign-in page in your browser and stores that login in its own folder, so your existing Claude Code and Codex logins stay as they are. To use a second ChatGPT workspace, add an account and choose the workspace during sign-in.

The Ollama card shows the memory your loaded models use, the GPU load of your Mac and the CPU load of Ollama. Its tokens per second cover the whole last request, including the time to load the model and read the prompt.

The gateway supports `POST /v1/messages`. Codex and Claude Code replies arrive in one piece. I have not confirmed image support.

### If you have CodexPool

Turn off "Start on main" in CodexPool. The Codex Pool card covers two services in the model list, and its ring also pulses for workers that a chat starts with `codex-pool`.

**Codex** uses your main account alone. The Router tells it to start no Pool workers, even if your `AGENTS.md` asks for them. You can still ask for the pool in a chat.

**Codex with Pool** plans on your main account and hands the project work to Pool workers. It starts them with `codex-pool exec` through the shell tool of the chat, several at once if the tasks are independent. Codex decides how to split the work, and small steps stay on the main account. For pure text work, the Router can also run text-only tasks on `gpt-6-luna` workers, at most one per enabled pool account and never more than 16.

**Codex Pool** skips the main account and sends the whole request through `codex-pool`. A rotation can send the same request again through another account.

The Codex Pool card shows the average use across the enabled workers, separately for each limit length. Codex reports percentages without absolute amounts, so every worker counts the same. The reset date is the next one in the group. The Router checks these limits every five minutes, and **Refresh** checks them at once. You need a `codex-pool` version with `status --json`.

The Router opens the CodexPool menu bar app when it starts, if your `codex-pool` command belongs to that app. You can turn this off in Settings under **Codex Pool**. Quitting the Router leaves CodexPool open. Pool requests also work while the CodexPool app is closed.

## Building

You need Xcode Command Line Tools. The script runs the router tests, builds the app and puts it into the repository folder:

```sh
bash install.command
```

macOS forgets the app's permissions after each build, such as access to external drives, because the default signature changes. To keep them, create a local signing certificate once and run the script again:

```sh
bash app/make_signing_cert.sh
```

It stores the certificate in your login keychain. The certificate is valid on your Mac for 10 years and does not replace an Apple Developer ID.

### Tests

```sh
(cd router && python3 -m unittest -q)
(cd plugin && npm ci && npm run typecheck && npm test && npm run test:cli)
```

The router tests use a temporary home folder and do not touch your Claude profiles. The CLI test needs `claude` on your PATH and talks to local test servers.

### Releases

Set the same version in `VERSION`, `plugin/package.json`, `plugin/package-lock.json` and `plugin/.claude-plugin/plugin.json`, write `docs/releases/<version>.md` and push the tag `v<version>`. GitHub Actions tests and builds the app for Apple silicon and Intel and publishes the release.

## Uninstall

Select **Plugin mode** and turn off the login item. Remove the plugin with the commands in the [plugin guide](plugin/README.md#uninstall), then delete the app and its data folder. To delete saved keys, remove the accounts under **API Providers** first.

## Disclaimer

This is an independent project. It is not affiliated with or endorsed by Anthropic, OpenAI, DeepSeek, Moonshot AI, Ollama, NVIDIA, OrcaRouter, OpenRouter, Munito AI, Vaaya, Kilo or TokenRouter. You use your own accounts and keys, and the terms of each service apply.

## Credits

The plugin includes code from [Ollama for Claude Code](https://github.com/ollama/ollama-claude-code), used under the [MIT License](plugin/LICENSE).

## Support

If you like what I do, you can buy me a coffee*:

<p align="center">
  <a href="https://ko-fi.com/knutwurst"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-on%20Ko--fi-00BFA5?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Support me on Ko-fi" width="380"></a>
</p>

<sub>*Any amount helps, even a small one. Your support shows me that people use this project and motivates me to keep developing it.</sub>

## License

GNU General Public License v3.0 or later, see [LICENSE](LICENSE). Additional terms under section 7 of the GPL apply, see [NOTICE](NOTICE). Forks are welcome, but they have to keep my copyright notices and the attribution on the About page, and say that they are a modified version of Claude Multi Router. The plugin in `plugin/` is under the [MIT License](plugin/LICENSE).

Copyright © 2026 Knutwurst.
