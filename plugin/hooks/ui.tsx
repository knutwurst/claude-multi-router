import type { EngineInterface, RenderInput } from 'claude-code'
import type { Mode, RouterModel, OpenMenu, ViewState } from '../types'
import { modelForMode, type route } from './settings'
import { pickerMenu } from './menu'
import type { Menu } from './menu'

const HELD_OFF = 'Claude responded instead of the Router. Check the plugin permission in managed settings.'

type UIActions = {
  setMode: (mode: Mode | 'never') => Promise<void>
  setModel: (model: string) => Promise<void>
  setEffort: (effort: string) => Promise<void>
  setOpenMenu: (open: OpenMenu) => Promise<void>
}

const selectLimit = 64
const selectPadding = 5
const effortColumns = 18
const modeColumns = 19

export const modeLabels: Record<Mode | 'never', string> = { never: 'Off', subagent: 'Subagents only', full: 'Full' }
export function effortName(value: string) {
  return value === 'xhigh' ? 'Extra high' : value.charAt(0).toUpperCase() + value.slice(1)
}
const modes = Object.entries(modeLabels).map(([value, label]) => ({ value, label }))

export function renderWelcome($: EngineInterface, e: RenderInput<'Welcome'>, model: string, showModels: () => Promise<void>, selected?: RouterModel) {
  const { Box, Button, Text } = $.ui.resolve(e)
  return <Box flexDirection="column" paddingX={1}>
    <Text><Text weight="bold">Claude Code</Text> <Text dimColor>v{e.props.version}</Text></Text>
    <Button key="welcome-model" plain onPress={showModels}>
      <Text wrap="truncate-end">{selected?.displayName ?? model} · Router</Text>
    </Button>
    {e.props.cwd ? <Text dimColor wrap="truncate-end">{e.props.cwd}</Text> : null}
  </Box>
}

export function renderUI($: EngineInterface, e: RenderInput<'AbovePrompt'>, state: ViewState & { route: ReturnType<typeof route> }, actions: UIActions) {
  const { Box, Select, Text } = $.ui.resolve(e)
  const { preferences } = state
  const { mode, model } = state.route
  const isTerminal = e.surface === 'terminal'
  const selected = state.models.find(one => one.name === model)
  const value = modelForMode(preferences, 'full')
  const warning = state.routingWarning
  const notice = state.notice || (preferences.enabled ? state.connectionIssue : undefined)
  const heldOff = preferences.enabled && warning?.model === model && (mode !== 'subagent' || warning.worker)

  let models = state.models.map(one => ({ value: one.name, label: one.displayName ?? one.name }))
  const current = models.find(one => one.value === value)
  const limit = selectLimit - (current ? 0 : 1)
  if (!isTerminal && models.length > limit) {
    models = models.slice(0, limit)
    if (current && !models.includes(current)) models[limit - 1] = current
  }
  if (!value) models.unshift({ value: '', label: 'Select a model' })
  else if (!current) models.unshift({ value, label: state.models.length ? `${value} (unavailable)` : value })

  const efforts = [{ value: 'default', label: 'Default effort' },
    ...(selected?.efforts ?? []).map(effort => ({ value: effort, label: effortName(effort) }))]
  const effort = preferences.fullEffort && selected?.efforts.includes(preferences.fullEffort) ? preferences.fullEffort : 'default'
  const modelColumns = Math.min(40, Math.max(...models.map(one => one.label.length)) + selectPadding)

  const slot = (menu: Menu, columns: number) => (
    <Box key={`${menu.key}-slot`} width={isTerminal ? undefined : columns} flexShrink={menu.key === 'model' ? 1 : 0} minWidth={0}>
      {isTerminal
        ? pickerMenu($, e, state.openMenu, menu, actions.setOpenMenu)
        : <Select key={menu.key} value={menu.value} options={menu.options} onSelect={menu.onSelect} />}
    </Box>
  )
  return (
    <Box key="router-bar" flexDirection="column" paddingX={1}>
      <Box key="controls" flexDirection="row" alignItems={isTerminal ? 'flex-start' : 'center'} columnGap={isTerminal ? 2 : 1}>
        {slot({ key: 'model', value, options: models, searchable: true, onSelect: actions.setModel }, modelColumns)}
        {slot({ key: 'reasoning-effort', value: effort, options: efforts, onSelect: actions.setEffort }, effortColumns)}
        {slot({ key: 'compact-mode', value: mode === 'off' ? 'never' : mode, options: modes,
          onSelect: choice => actions.setMode(choice as Mode | 'never') }, modeColumns)}
      </Box>
      {heldOff ? <Text key="held-off" color="warning">{HELD_OFF}</Text> : null}
      {notice ? <Text key="notice" color="warning">{notice}</Text> : null}
    </Box>
  )
}
