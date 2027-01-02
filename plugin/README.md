# Claude Multi Router plugin

The plugin adds `/router` to Claude Code in the terminal and in Claude Desktop's local Code tab. Choose a model from the [Claude Multi Router app](https://github.com/knutwurst/claude-multi-router) for each chat. Keep the app running while you use its models.

## Commands

| Command | Main chat | Subagents |
|---|---|---|
| `/router off` | Claude Code's own model | Claude Code's own model |
| `/router subagent` | Claude Code's own model | Router model |
| `/router full` | Router model | Router model |

- The bar above the prompt holds the service, the model, the reasoning effort and a three-step switch: **Off**, **Subagents** or **On**. **On** equals `/router full`.
- The dot on the left is green while the plugin reaches the selected service and red when it does not. The plugin checks every 10 seconds.
- `/router model` opens the model list in the terminal. `/router model ID` selects a model by its ID.
- `/router effort high` changes the reasoning effort. `/router effort default` clears it.
- `/router ollama NAME` selects a local Ollama model.
- `/router load [NAME]` loads a local Ollama model before you need it, `/router unload [NAME]` frees its memory. Without a name, both use the Ollama model of this chat.

New chats start with the last setting you chose in any chat: service, model, reasoning effort and mode. Before your first choice, routing is off. Claude Code saves your choice per chat, so a change in one chat does not affect other chats you already use. If the switch is on **Off**, a line below the bar says that Claude answers. Picking a service, model or favorite moves the switch from **Off** to **On** and leaves **Subagents** as it is. `/router model ID` does the same.

The app controls the list. The services appear in the order of your cards. Open **Select models** there to hide services or single models. Open chats pick up a change within about 10 seconds, without `/reload-plugins`. Claude Desktop shows up to 64 entries in the plugin's picker.

Click the star in the bar to save the current model as a favorite, and click it again to remove it. The **Favorites** menu next to it switches between saved models. Each favorite keeps the reasoning effort you last used with it, and all chats share the list.

## Limits

- WebFetch and server-managed tools do not work in full mode.
- If a request fails, the plugin reports the error and does not switch to another provider.
- **Codex** uses your main Codex account alone and starts no Pool workers. **Codex with Pool** plans on the main account and hands work to Pool workers. **Codex Pool** sends the whole request to a pool account. Both need CodexPool, an extra tool that is not public. Without it, the picker leaves them out.
- "Codex with Pool" starts Pool workers in addition to its own requests. Subagents send their own requests on top.
- If Claude Desktop blocks your input before the plugin runs, the plugin cannot reroute it. I have not tested this with an exhausted Claude limit.

The selected service receives the chat history, project content and tool results in your requests.

## Ollama

Start Ollama, or let the Claude Multi Router app start it, to see installed models as **Ollama · NAME**. The plugin talks to `127.0.0.1:11434` without the gateway. After each answer it reports the model name, token counts and duration to the app on your Mac, so the app can show them. It does not report chat content. Tool use needs a model that supports it.

Ollama reuses the part of a chat it has already read. Claude Code puts a line with a changing ID at the start of each chat, which forced Ollama to read the chat from the beginning each time. The plugin removes that line for Ollama. After each answer it asks Ollama to keep the model loaded, for 30 minutes by default. The model occupies its memory for that long. If Ollama still reads an earlier chat again, the plugin says so in the chat.

To change the time, open **Ollama** in the app's settings and choose **Manage models**. You can pick a time up to 7 days or keep models loaded until you unload them. The same window loads and unloads each model.

## Install

In the app's settings, open **General** and choose **Install plugin**. You need Claude Code 2.1.358 or newer.

To install it from a clone instead, run these commands in the `plugin` folder and keep the folder in place:

```sh
claude plugin marketplace add "$PWD"
claude plugin install router@multi-router --scope user
```

Run `/reload-plugins` in open sessions. Each `CLAUDE_CONFIG_DIR` has its own plugins, so install it once per profile. Disable the Ollama plugin in the same profile, because both plugins handle the same requests.

## Uninstall

```sh
claude plugin uninstall router@multi-router --scope user
claude plugin marketplace remove multi-router
```

## License

[MIT](LICENSE). The plugin includes code from [Ollama for Claude Code](https://github.com/ollama/ollama-claude-code).
