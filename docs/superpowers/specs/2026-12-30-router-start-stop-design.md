# Router Start/Stop Control

## Intent and goals
Add a control in the main window so you can stop and restart the gateway without quitting the app. Keep the existing automatic start on app launch. Show the gateway status alongside the control.

## Non-goals
Do not change menu-bar click behavior, startup policy, or Ollama lifecycle.

## Approaches
- Add a `Start Router` / `Stop Router` button beside the existing gateway status in the window header. This uses the app's existing process owner and keeps status and action together.
- Add the control to the menu-bar context menu. This leaves the window status separate and changes the existing menu interaction.

Use the window-header button. It matches the existing gateway status and avoids changing menu-bar behavior.

## Behavior
When the gateway is running, the button says `Stop Router` and terminates the owned server process without quitting the app. When stopped, it says `Start Router` and starts the server through the existing launch path. Update the label, enabled state, and gateway status during transitions and after launch failures or unexpected process termination. Keep automatic start on app launch unchanged.

## Constraints and implementation calls
Keep this in the existing Swift app lifecycle and window UI. Reuse the current process configuration and status display; add only the lifecycle state and UI wiring needed for a reliable toggle. Add focused coverage where the existing test structure supports it, then type-check the Swift app.
