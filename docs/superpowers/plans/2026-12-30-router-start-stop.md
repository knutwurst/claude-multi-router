# Router Start/Stop Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a window-header button to start or stop the gateway without quitting the app.

**Architecture:** Keep `RouterApp` as the owner of the gateway `Process`. Drive a single button's title, enabled state, and gateway status from process lifecycle events; retain automatic start at app launch.

**Tech Stack:** Swift, Cocoa/AppKit, macOS; verify with `xcrun swiftc -swift-version 5 -typecheck app/*.swift`.

**Spec:** [docs/superpowers/specs/2026-12-30-router-start-stop-design.md](../specs/2026-12-30-router-start-stop-design.md)

## Global Constraints

- Keep automatic start on app launch unchanged.
- Stopping the gateway must not quit the app or change Ollama lifecycle.
- Keep the existing menu-bar click behavior.
- Reuse the existing process configuration and gateway status display.

## Review Focus

- Stop requested during startup: disable repeated lifecycle actions until termination completes.
- Unexpected process exit: expose Start Router and a stopped status so the user can recover.
- Launch failure or missing bundled router: leave the control usable for another attempt and show the failure.
- Health check fails while the owned process is alive: do not report the process as stopped solely from reachability.
- App termination: preserve existing cleanup and avoid treating app shutdown as a user-requested restart.

---

### Task 1: Add a Router lifecycle toggle

**Files:**
- Modify: `app/main.swift`

**Interfaces:**
- Consumes: `configuredProcess(serve)`, `showGateway`, and `refreshGatewayStatus`.
- Produces: a `RouterApp` header button that invokes the existing start path or terminates the owned server process, with state synchronized on launch, termination, failure, and manual stop.

- [ ] **Step 1: Add lifecycle-state coverage if supported by the existing app test structure**

  Cover running → stopping → stopped, stopped → starting → running, launch failure, and unexpected process termination. If no app-level test harness exists, keep this behavior in the app lifecycle and verify the full Swift source type-checks in Step 4.

- [ ] **Step 2: Add a `routerToggleButton` and lifecycle state to `RouterApp`**

  Place the button beside the existing gateway status in the header. Set its title to Start Router while stopped and Stop Router while the owned process is running. Disable it during a start/stop transition. Keep it enabled after a launch failure so the user can retry.

- [ ] **Step 3: Wire `toggleRouter(_:)` to the owned process**

  On start, call the existing `startServer()` path. On stop, terminate `server` only when it is running, show a stopping status, and let the termination handler publish the stopped state. Update the button and status on process launch, termination, launch error, and missing executable. Keep `refreshGatewayStatus()` from overwriting an intentional stopped state with a reachability error. Preserve application-termination cleanup.

- [ ] **Step 4: Type-check the app**

  Run: `xcrun swiftc -swift-version 5 -typecheck app/*.swift`

  Expected: exit status 0 with no diagnostics.
