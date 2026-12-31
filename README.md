# Claude Multi Router

Use DeepSeek, Codex and Claude Code models in Claude Desktop and Claude Code on your Mac. This repository contains two parts that share one local gateway:

| Part | Folder | What it does |
|---|---|---|
| Menu bar app and gateway | `app/`, `router/` | Runs the gateway on `127.0.0.1:17843`, stores your settings, shows usage and controls the model list |
| Claude Code plugin | `plugin/` | Adds `/router` to Claude Code, so you can choose a model for each chat |

## Plugin mode or Third-party mode

The switch in the app changes the Claude Desktop profile. In Plugin mode, Claude Desktop stays as you know it. In Third-party mode, it runs as its third-party version. The gateway runs in both modes while the app is open.

| | Plugin mode | Third-party mode |
|---|---|---|
| Claude Desktop | Your usual profile, projects and chats | A separate gateway profile |
| Model choice | `/router` in a Code chat or terminal session | Claude Desktop's own model picker |
| Plugin | Works. `/router off` returns to your Claude login. | Works if you installed it in the active Claude Code profile. `/router off` returns to the model in Claude's picker. |
| Without the plugin | Claude only | Models from the app's list |

Use Plugin mode with the plugin for daily work. Use Third-party mode if you want Claude Desktop itself to run on other models. Restart Claude Desktop after you change the mode.

Use the switch at the top of the app window to change the mode. A click on the menu bar icon opens the Router as a popup. It closes when you click somewhere else or press Escape, and the Router keeps running. The window button next to the gear opens it as a separate window that stays open until you choose **Close**. With the Dock icon turned on, the Router always opens as a window. **Quit Router** stops it. The app asks first and tells you if requests are still running.

I tested both plugin cases with the Claude Code CLI and local test servers. I have not tested the plugin inside a running Claude Desktop in Third-party mode.

## Choose the models in the list

Click **Select models** in the app. Clear the checkbox of a service or a single model and save. Disabled entries disappear from the plugin picker and from Third-party mode, and the gateway rejects requests for them. For example, leave only **Codex with Pool** checked to hide Claude, DeepSeek and plain Codex.

Keep at least one Third-party model enabled. **Ollama** controls the local Ollama models that the plugin adds. In Third-party mode, restart Claude Desktop to load the new list.

## Load local models

In Settings, open **Ollama** and choose **Manage models** to load a model before you need it, or to unload it and free its memory. **Keep loaded** sets how long a model stays in memory after an answer: 30 minutes by default, any time up to 7 days, or until you unload it. A new time also applies to models that are loaded now. Loading a model does not read a chat in advance, so the first message of a chat still takes its full time.

The Router can run Ollama in the background, so you don't have to open the Ollama app. The app must stay installed, because it contains the `ollama` program. Click **Start** in the same window, or check **Start and stop Ollama with the Router**. The Router uses the model folder and context length from your Ollama settings and accepts connections from this Mac only. If the model folder is on a drive that is not connected, the Router tries again every 30 seconds for about 10 minutes. It never stops an Ollama that you started yourself.

## Install

You need macOS 13 or newer, Xcode Command Line Tools and Python 3.9 or newer. Add the services you want to use:

- **DeepSeek:** an API key
- **Codex:** the Codex CLI or the ChatGPT app, signed in
- **Codex with Pool:** the `codex-pool` command from CodexPool, with "Start on main" turned off
- **Claude Code:** the `claude` CLI with a Pro, Max, Team or Enterprise login
- **Third-party mode:** existing Claude Desktop configuration files, including the gateway profile folder

Run the installer from the repository folder, then open `Claude Multi Router.app`:

```sh
bash install.command
```

macOS forgets the app's permissions after each build, such as access to external drives, because the default signature changes. To keep them, create a local signing certificate once and run the installer again:

```sh
bash app/make_signing_cert.sh
```

The script stores the certificate in your login keychain. It is valid on your Mac for 10 years and does not replace an Apple Developer ID.

The script runs the router tests, builds the app and signs it ad hoc. Keep Python installed, because the app starts the gateway with it.

Open Settings to save a DeepSeek key, start the app at login or show a Dock icon. In **General**, choose **Install plugin** to add or update the plugin, then run `/reload-plugins` in open sessions. The [plugin guide](plugin/README.md) lists the commands.

## Local settings

The app keeps your data in `~/Library/Application Support/Claude Multi Router`, outside this repository:

| File | Content |
|---|---|
| `config.json` | DeepSeek key, gateway token, model selection and usage counters |
| `plugin.json` | Port, gateway token and the Ollama switch for the plugin |
| `local.json` | Optional paths that you create yourself |
| `original/` | Claude Desktop configuration saved before the first mode change |

The app limits these files to your user account. Do not share them.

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

DeepSeek uses an HTTPS API. Save a separate key after selecting a custom address. Use a loopback address for Ollama. Stop Router-managed Ollama before changing its executable, model folder or address. If you installed an earlier version of the Claude Code plugin, install the bundled update from General and run `/reload-plugins` before using a custom Ollama address in Claude Code.

In the main window, **Reset usage totals** starts a new counting period. It keeps recent request history and provider limits. Account changes and provider limit resets do not reset these totals.

## Workflow rules for external models

To share rules with Codex, DeepSeek and Codex Pool workers, set `external_rules_file` in the Router's `local.json` to the absolute path of your `CLAUDE.md`. Add one pair of markers on their own lines:

```markdown
<!-- router:external-rules -->
Work on the default branch. Create a branch or worktree only when I ask.
<!-- /router:external-rules -->
```

The Router reads the marked section for each matching request. A missing file or an invalid marker pair adds no rules. Put only text you want those providers to receive inside the markers. This setting does not remove anything Claude Code already sends as request context. Claude Code still applies its local tool permissions.

## Usage and privacy

The dashboard counts requests, errors and tokens per service. "Unconfirmed" means that the reply contained no model ID. Limits come from the last CLI response and can be out of date. The app stores metadata for the last 100 requests and no chat text.

The gateway listens on `127.0.0.1` and requires its token. It sends your prompt, chat history and tool results to the service you choose. With Codex Pool, a rotation can send the same request again through another account.

"Codex with Pool" runs on your main Codex account. The coordinator can split a request into parallel text-only tasks for `gpt-6-luna` pool workers, at most one per enabled pool account and never more than 16. Simple requests run without workers. When it delegates, the main account handles two calls: the plan and the final answer.

The Router keeps Codex chats open in memory and sends only the new messages, so Codex can serve the earlier part from its prompt cache. The first request of a chat costs the full input. The same applies after you switch the model, service or account, edit earlier messages, compact the chat, restart the Router or pause for more than an hour. The app shows the cached share per service and for the latest request. DeepSeek and Claude chats use the cache the same way.

The Router checks each follow-up request that arrives within five minutes. If a service charges the earlier chat again, its card turns red and counts the miss. After two misses in a row of 20,000 tokens or more, the Router stops the next request with an error. Send the message again to continue anyway. Ollama runs on your Mac without token costs, so the Router does not check it.

The Claude and Codex cards show the 5-hour and 7-day limits and refresh them every minute while the window is open. The menu on each card picks the account the Router uses. "Add account" opens the sign-in page in your browser and stores that login in its own folder, so your existing Claude Code and Codex logins stay as they are. To use a second ChatGPT workspace, add an account and choose the workspace during sign-in.

The Codex with Pool card shows the average use across the enabled workers, separately for each limit length. Codex reports percentages without absolute amounts, so every worker counts the same. The reset date is the next one in the group. The Router checks these limits every five minutes, and **Refresh** checks them at once. You need a `codex-pool` version with `status --json`.

The Router opens the CodexPool menu bar app when it starts, if your `codex-pool` command belongs to that app. You can turn this off in Settings under **Codex Pool**. Quitting the Router leaves CodexPool open. Pool requests also work while the CodexPool app is closed.

"Pool only" skips the main account and sends the whole request through `codex-pool`. The app lists the Luna models here, because free ChatGPT accounts in the pool reject the larger ones.

The gateway supports `POST /v1/messages`. Codex and Claude Code replies arrive in one piece. I have not confirmed image support.

## Development

```sh
(cd router && python3 -m unittest -q)
(cd plugin && npm ci && npm run typecheck && npm test && npm run test:cli)
```

The router tests use a temporary home folder and do not touch your Claude profiles. The CLI test needs `claude` on your PATH and talks to local test servers.

## Uninstall

Select **Plugin mode** and turn off the login item. Remove the plugin with the commands in the [plugin guide](plugin/README.md#uninstall), then delete the app and its data folder.

## Credits

The plugin includes code from [Ollama for Claude Code](https://github.com/ollama/ollama-claude-code), used under the [MIT License](plugin/LICENSE).
