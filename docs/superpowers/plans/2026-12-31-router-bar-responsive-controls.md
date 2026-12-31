# Router Bar Responsive Controls Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep the service, model, and effort dropdowns readable by making the three mode buttons shed their labels first as the prompt bar narrows.

**Architecture:** Update the existing AbovePrompt renderer in `plugin/hooks/ui.tsx` to render only two layouts: wide with all mode labels, and narrow with labels removed from all mode buttons while preserving active/inactive marks. Keep the existing dropdown sizing and model-label fitting behavior. Update `plugin/scripts/test-ui.mjs` to assert the two states and unchanged dropdown widths.

**Tech Stack:** TypeScript, TSX, Node.js UI test harness.

**Spec:** Approved behavior in the conversation: two states only; wide buttons show labels; narrow buttons lose labels before dropdowns shrink; model name continues to truncate as needed; mode buttons retain accessible names.

## Global Constraints

- Do not add a separate compact state.
- Preserve the existing dropdown minimum widths and interaction behavior.
- Preserve mode identity and accessible button names in the narrow state.

## Review Focus

- Narrow prompt bar with any selected mode: mode remains identifiable and selectable after labels disappear.
- Narrow prompt bar with long model name: truncate the model label only after mode labels disappear.
- Button accessible names: remain meaningful when visible labels are removed.

---

### Task 1: Make mode buttons responsive

**Files:**
- Modify: `plugin/hooks/ui.tsx`
- Modify: `plugin/scripts/test-ui.mjs`

**Interfaces:**
- Consumes: existing `renderUI`, `modeButtons`, `draftColumns`, and UI test `draftAt` helpers.
- Produces: wide mode buttons with `Off`, `Subagents`, and `On`; narrow mode buttons with only their active/inactive mark, while their accessible labels continue to identify each mode.

- [ ] **Step 1: Update UI assertions first**

  Cover wide labels, narrow labels removed, active state still visible, accessible names preserved, and dropdown widths unchanged. Use `draftAt` at widths on either side of the mode-label threshold.

- [ ] **Step 2: Run the focused UI test and confirm it fails**

  Run: `cd plugin && node scripts/test-ui.mjs`

  Expected: failure on the narrow-state assertions because the renderer currently keeps all mode labels.

- [ ] **Step 3: Implement two-state mode labels in `plugin/hooks/ui.tsx`**

  Derive the available mode-button width from the current `bodyColumns` after accounting for the existing fixed controls and spacing. Keep labels in the wide state; in the narrow state render only each button's active/inactive mark. Set each button's accessibility label to its full mode name. Do not change dropdown sizing or introduce an intermediate mode.

- [ ] **Step 4: Run focused UI tests**

  Run: `cd plugin && node scripts/test-ui.mjs`

  Expected: all UI assertions pass.

- [ ] **Step 5: Run plugin typecheck**

  Run: `cd plugin && npm run typecheck`

  Expected: exit status 0.
