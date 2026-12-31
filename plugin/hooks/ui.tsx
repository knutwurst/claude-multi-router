import type { EngineInterface, RenderInput } from 'claude-code'
import type { Mode, RouterModel, OpenMenu, ViewState } from '../types'
import { modelForMode, type route } from './settings'
import { sliderSegment, statusDot } from './graphics'
import { fitLabel, shorten } from './fit'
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
const draftRequest = 'above-prompt-draft'
const draftRows = 9
const draftColumns = { status: 1.4, service: 15, effort: 11, modes: 23, padding: 2 }
const draftModelMinimum = 7
const serviceColumns = 17
const effortColumns = 13
const controlColumns = 28
const spacingColumns = 6

export const modeLabels: Record<Mode | 'never', string> = { never: 'Off', subagent: 'Subagents', full: 'On' }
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

function serviceOf(label: string) {
  const split = label.lastIndexOf(' · ')
  return split < 0 ? { service: 'Other', short: label } : { service: label.slice(0, split), short: label.slice(split + 3) }
}

export function renderUI($: EngineInterface, e: RenderInput<'AbovePrompt'>, state: ViewState & { route: ReturnType<typeof route> }, actions: UIActions) {
  const els = $.ui.resolve(e)
  const { Box, Button, Select, Text } = els
  const Svg = e.surface !== 'terminal' && 'Svg' in els ? els.Svg : undefined
  const { preferences } = state
  const { mode, model } = state.route
  const isTerminal = e.surface === 'terminal'
  const isDesktop = e.surface === 'desktop'
  // Before the first message the desktop app draws buttons and inputs, but drops every Select.
  const isDraft = isDesktop && e.requestId === draftRequest
  const selected = state.models.find(one => one.name === model)
  const value = modelForMode(preferences, 'full')
  const warning = state.routingWarning
  const notice = state.notice || (preferences.enabled ? state.connectionIssue : undefined)
  const heldOff = preferences.enabled && warning?.model === model && (mode !== 'subagent' || warning.worker)

  const entries = state.models.map(one => ({ value: one.name, label: one.displayName ?? one.name, ...serviceOf(one.displayName ?? one.name) }))
  const current = entries.find(one => one.value === value)
  const service = current?.service ?? (value ? '' : entries[0]?.service ?? '')
  const services = [...new Set(entries.map(one => one.service))].map(name => ({ value: name, label: name }))
  if (!service) services.unshift({ value: '', label: 'Service' })
  const pickService = async (name: string) => {
    const candidates = entries.filter(one => one.service === name)
    const target = candidates.find(one => one.short === current?.short) ?? candidates[0]
    if (target && target.value !== value) await actions.setModel(target.value)
  }

  let models = isDesktop ? entries.filter(one => one.service === service).map(one => ({ value: one.value, label: one.short }))
    : entries.map(({ value, label }) => ({ value, label }))
  const limit = selectLimit - (current ? 0 : 1)
  if (!isTerminal && models.length > limit) {
    const active = models.find(one => one.value === value)
    models = models.slice(0, limit)
    if (active && !models.includes(active)) models[limit - 1] = active
  }
  if (!value) models.unshift({ value: '', label: 'Select a model' })
  else if (!current) models.unshift({ value, label: state.models.length ? 'Unavailable model' : 'Loading models' })

  const efforts = [{ value: 'default', label: 'Default' },
    ...(selected?.efforts ?? []).map(effort => ({ value: effort, label: effortName(effort) }))]
  const effort = preferences.fullEffort && selected?.efforts.includes(preferences.fullEffort) ? preferences.fullEffort : 'default'
  const modelColumns = Math.max(16, Math.floor(e.props.bodyColumns - serviceColumns - effortColumns - controlColumns - spacingColumns))
  const position = mode === 'off' ? 'never' : mode
  const status = state.isConnected === undefined ? 'checking' : state.isConnected ? 'connected' : 'down'
  const statusLabel = { checking: 'Checking the Router', connected: 'Router connected', down: 'Router not reachable' }[status]
  const statusColor = { checking: 'inactive', connected: 'success', down: 'error' }[status]

  const modelLabel = models.find(one => one.value === value)?.label ?? value ?? ''
  const draftModelColumnsWithModeLabels = e.props.bodyColumns - Object.values(draftColumns).reduce((sum, columns) => sum + columns, 0)
  const modeLabelsVisible = isDraft
    ? draftModelColumnsWithModeLabels >= draftModelMinimum + draftColumns.padding
    : !isDesktop || modelColumns > 16
  const modeButtons = modes.map(one => {
    const isActive = one.value === position
    // The draft drops pictures inside buttons, so text must show the active mode.
    const mark = isActive ? '●' : '○'
    return { ...one, isActive, text: isDesktop ? `${mark}${modeLabelsVisible ? ` ${one.label}` : ''}` : one.label }
  })
  const draftModeColumns = modeLabelsVisible ? draftColumns.modes : modes.length
  const draftModelColumns = e.props.bodyColumns - draftColumns.status - draftColumns.service - draftColumns.effort - draftModeColumns - draftColumns.padding
  const responsiveModelColumns = modeLabelsVisible ? modelColumns : Math.max(16, Math.min(
    modelColumns + controlColumns - modes.length,
    e.props.bodyColumns - serviceColumns - effortColumns - spacingColumns - modes.length
  ))
  const serviceMenu: Menu = { key: 'service', value: service, options: services, onSelect: pickService }
  const modelMenu: Menu = { key: 'model', title: isDraft ? shorten(modelLabel, draftModelColumns) : undefined, value, options: models, searchable: true, onSelect: actions.setModel }
  const effortMenu: Menu = { key: 'reasoning-effort', value: effort, options: efforts, onSelect: actions.setEffort }
  const draftMenu = (menu: Menu, part: Menu['part']) => pickerMenu($, e, state.openMenu, { ...menu, part, searchable: menu.options.length > draftRows }, actions.setOpenMenu)
  const modelStart = draftColumns.status + draftColumns.service
  const opened = isDraft ? [{ menu: serviceMenu, start: draftColumns.status }, { menu: modelMenu, start: modelStart }, { menu: effortMenu, start: modelStart + Math.max(0, draftModelColumns) }]
    .find(one => one.menu.key === state.openMenu?.key) : undefined

  // Draft buttons never cut their text: service and effort fit their longest text, the model gets the rest.
  // Its slot starts small and grows, so the row only wraps when even a shortened name has no room.
  const field = (menu: Menu, columns: number) => (
    <Box key={`${menu.key}-slot`} width={isDesktop ? columns : undefined} flexGrow={isDesktop && menu.key === 'model' ? 1 : 0} flexShrink={menu.key === 'model' && !isDraft ? 1 : 0} minWidth={isDraft ? undefined : 0}>
      {isDraft ? draftMenu(menu, 'button') : isTerminal
        ? pickerMenu($, e, state.openMenu, menu, actions.setOpenMenu)
        : <Select key={menu.key} value={menu.value} onSelect={menu.onSelect}
          options={isDesktop ? menu.options.map(one => ({ ...one, label: fitLabel(one.label, columns) })) : menu.options} />}
    </Box>
  )
  return (
    <Box key="router-bar" flexDirection="column" paddingX={1}>
      <Box key="controls" flexDirection="row" flexWrap={isDraft ? 'wrap' : undefined} alignItems={isTerminal ? 'flex-start' : 'center'} columnGap={isTerminal ? 2 : isDraft ? 0 : 1}>
        <Box key="status" flexShrink={0}>
          {Svg ? <Svg source={statusDot(status)} alt={statusLabel} width={12} height={12} /> : <Text color={statusColor}>●</Text>}
        </Box>
        {isDesktop ? field(serviceMenu, isDraft ? draftColumns.service : serviceColumns) : null}
        {field(modelMenu, isDraft ? draftModelMinimum : responsiveModelColumns)}
        {field(effortMenu, isDraft ? draftColumns.effort : effortColumns)}
        <Box key="mode" flexDirection="row" flexShrink={0} columnGap={isDesktop ? 0 : 1}>
          {modeButtons.map(({ isActive, text, ...one }, index) => (
            <Button key={`mode-${one.value}`} plain label={one.label} onPress={() => actions.setMode(one.value as Mode | 'never')}>
              {isDesktop && Svg && !isDraft && modeLabelsVisible
                ? <Svg source={sliderSegment(one.label, index, isActive)} alt={one.label} width={78} height={28} />
                : <Text size={isDraft ? 'footnote' : undefined} weight={isActive ? 'bold' : undefined} color={isDraft && isActive ? 'success' : undefined} dimColor={!isActive}>{text}</Text>}
            </Button>
          ))}
        </Box>
      </Box>
      {opened ? <Box key="draft-list" paddingLeft={opened.start}>{draftMenu(opened.menu, 'list')}</Box> : null}
      {heldOff ? <Text key="held-off" color="warning">{HELD_OFF}</Text> : null}
      {notice ? <Text key="notice" color="warning">{notice}</Text> : null}
    </Box>
  )
}
