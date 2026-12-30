import type { EngineInterface, RenderElement, RenderInput } from 'claude-code'
import type { Mode, RouterModel, OpenMenu, ViewState } from '../types'
import { modelForMode, type route } from './settings'
import { routerSvg } from './icons'
import { pickerMenu } from './menu'
import type { Menu } from './menu'
import { displayName } from './catalog'

const HELD_OFF = 'Claude responded instead of the Router. Check the plugin permission in managed settings.'
const ROUTING_NOTICE = 'When routing is enabled, the selected Router service receives the existing chat context, project contents, and tool results.'

type UIActions = {
  showTerminalModels: () => Promise<void>
  setMode: (mode: Mode | 'never') => Promise<void>
  setModel: (model: string) => Promise<void>
  setEffort: (effort: string) => Promise<void>
  toggleSettings: () => Promise<void>
  setOpenMenu: (open: OpenMenu) => Promise<void>
}

const settingsButtonColumns = 3.75
const selectLimit = 64

export const modeLabels: Record<Mode | 'never', string> = { full: 'Full', subagent: 'Subagents only', never: 'Off' }
export function effortName(value: string) {
  return value === 'xhigh' ? 'Extra high' : value.charAt(0).toUpperCase() + value.slice(1)
}
const modes = Object.entries(modeLabels).map(([value, label]) => ({ value, label }))

function subagentLabel(models: string[], main: string) {
  const first = models[0]
  if (!first) return
  const count = `${models.length} ${models.length === 1 ? 'subagent' : 'subagents'}`
  const distinct = new Set(models).size
  if (distinct > 1) return `${count} · ${distinct} models`
  return first === main ? count : `${count} · ${displayName(first)}`
}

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

export async function renderUI($: EngineInterface, e: RenderInput<'AbovePrompt'>, state: ViewState & { route: ReturnType<typeof route> }, actions: UIActions) {
  const els = $.ui.resolve(e)
  const { Box, Button, Select, Text } = els
  const { preferences } = state
  const { mode, model } = state.route
  const selected = state.models.find(one => one.name === model)
  const window = state.modelWindow?.model === model && state.modelWindow.endpoint === state.endpoint ? state.modelWindow : undefined
  const isTerminal = e.surface === 'terminal'
  const isDesktop = e.surface === 'desktop'
  const Svg = isDesktop && 'Svg' in els ? els.Svg : undefined
  const closeIcon = isDesktop ? '✕' : '×'
  const settingsIcon = state.settingsOpen ? closeIcon : '⋯'
  const settingsName = state.settingsOpen ? 'Close Router settings' : 'Open Router settings'
  const menuKey = state.openMenu?.key
  const openRow = isTerminal && (menuKey === 'model' || menuKey === 'compact-mode' || menuKey === 'reasoning-effort') ? menuKey : undefined
  const stackedFields = e.props.bodyColumns < 52
  const settingsGap = isDesktop ? 'sm' : isTerminal ? 0 : 0.5
  const field = (label: string, control: (inlineLabel?: string) => RenderElement) => {
    if (!isDesktop) return control(label)
    return <Box key={label} flexDirection={stackedFields ? 'column' : 'row'}
      alignItems={stackedFields ? 'flex-start' : 'center'} columnGap="md" rowGap="xs">
      <Box width={stackedFields ? undefined : 15} flexShrink={0}><Text dimColor>{label}</Text></Box>
      <Box flexDirection="column" alignItems="flex-start" width={stackedFields ? '100%' : undefined} minWidth={0} flexShrink={1}>
        {control()}
      </Box>
    </Box>
  }
  const picker = (menu: Menu) => isTerminal
    ? pickerMenu($, e, state.openMenu, menu, actions.setOpenMenu)
    : <Select key={menu.key} label={menu.label} value={menu.value} options={menu.options} onSelect={menu.onSelect} />
  const native = mode === 'subagent'
  const modelId = !preferences.enabled ? '' : native ? await $.session.model().catch(() => '') : model
  const summary = native ? 'Claude · Subagents: ' + (selected?.displayName ?? model) : selected?.displayName ?? model
  const showModels = isTerminal ? actions.showTerminalModels : actions.toggleSettings
  const subagents = state.workers && subagentLabel(state.workers.map(worker => worker.model), native ? '' : modelId)
  const notice = state.notice || (preferences.enabled || state.settingsOpen ? state.connectionIssue : undefined)
  const warning = state.routingWarning
  function modelControl(label?: string) {
    const value = modelForMode(preferences, 'full')
    const rows = isTerminal && openRow !== 'model' && selected?.name === value ? [selected] : state.models
    let options = rows.map(one => ({ value: one.name, label: one.displayName ?? one.name }))
    const current = options.find(one => one.value === value)
    const limit = selectLimit - (current ? 0 : 1)
    if (!isTerminal && options.length > limit) {
      options = options.slice(0, limit)
      if (current && !options.some(one => one.value === value)) options[limit - 1] = current
    }
    if (!value) options.unshift({ value: '', label: 'Select a model' })
    else if (!current) {
      const checked = window?.model === value || state.connectionIssue || state.models.length
      options.unshift({ value, label: checked ? `${value} (unavailable)` : value })
    }
    return picker({ key: 'model', label, value, options, searchable: true, onSelect: actions.setModel })
  }
  return (
    <Box key="router-bar" flexDirection="column" paddingX={1} rowGap={isTerminal ? 0 : 0.5}>
      <Box key="summary" flexDirection="row" alignItems="center" flexWrap="wrap" columnGap={1}>
        {Svg ? <Svg source={routerSvg()} alt="Local Router" width={16} height={16} /> : null}
        <Box flexDirection="row" alignItems="center" flexWrap="wrap" columnGap={1} flexGrow={1} flexShrink={1} minWidth={0}>
          {mode === 'off' ? <Text dimColor>{'Router off'}</Text> : null}
          {native ? <Text key="summary-status" weight="bold" color="claude" wrap="truncate-end">{summary}</Text> : null}
          {mode === 'full' ? <Button key="summary-status" plain onPress={showModels}>
            <Text weight="bold" wrap="truncate-end">{summary}</Text>
          </Button> : null}
          {subagents ? <Text key="summary-subagents" dimColor wrap="truncate-end">{subagents}</Text> : null}
        </Box>
        {picker({ key: 'compact-mode', label: '', value: mode === 'off' ? 'never' : mode,
          options: modes, onSelect: value => actions.setMode(value as Mode | 'never') })}
        {selected?.efforts.length && preferences.enabled ? picker({ key: 'reasoning-effort', label: 'Reasoning effort', value: preferences.fullEffort ?? 'default',
          options: [{ value: 'default', label: effortName('default') }, ...selected.efforts.map(effort => ({ value: effort, label: effortName(effort) }))],
          onSelect: actions.setEffort }) : null}
        {isDesktop ? (
          <Box key="settings-control" flexDirection="row" alignItems="center" columnGap={0} flexShrink={0}>
            <Box width={settingsButtonColumns} flexShrink={0} alignItems="center" justifyContent="center">
              <Text dimColor>{settingsIcon}</Text>
            </Box>
            <Box width={settingsButtonColumns} marginLeft={-settingsButtonColumns} flexShrink={0} alignItems="stretch" overflow="visible">
              <Button key="settings" plain dimColor label={`\u2003\u2003${settingsName}`} onPress={actions.toggleSettings} />
            </Box>
          </Box>
        ) : (
          <Button key="settings" plain dimColor label={settingsName} onPress={actions.toggleSettings}>
            {settingsIcon}
          </Button>
        )}
      </Box>
      {preferences.enabled || state.settingsOpen ? <Text key="routing-notice" color="warning">{ROUTING_NOTICE}</Text> : null}
      {preferences.enabled && warning?.model === model && (!native || warning.worker) ? (
        <Text key="held-off" color="warning">{HELD_OFF}</Text>
      ) : null}
      {notice ? <Text key="notice">{notice}</Text> : null}
      {state.settingsOpen ? (
        <Box key="settings-panel" flexDirection="column" paddingTop={isDesktop ? 'md' : undefined} rowGap={settingsGap}>
          {!openRow || openRow === 'model' ? field('Model', modelControl) : null}
        </Box>
      ) : null}
    </Box>
  )
}
