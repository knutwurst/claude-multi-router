import type { EngineInterface, RenderInput } from 'claude-code'
import type { Favorite, Mode, RouterModel, OpenMenu, ViewState } from '../types'
import { modelForMode, type route } from './settings'
import { serviceOf, modelNote } from './catalog'
import { statusDot } from './graphics'
import { fitBar } from './fit'
import { pickerMenu } from './menu'
import type { Menu } from './menu'

const OFF = 'The Router is off. Claude answers in this chat.'
const HELD_OFF = 'Claude responded instead of the Router. Check the plugin permission in managed settings.'

type UIActions = {
  setMode: (mode: Mode | 'never') => Promise<void>
  setService: (service: string, fallback: string) => Promise<void>
  setModel: (model: string) => Promise<void>
  setEffort: (effort: string) => Promise<void>
  setOpenMenu: (open: OpenMenu) => Promise<void>
  toggleFavorite: () => Promise<void>
  setFavorite: (favorite: Favorite) => Promise<void>
}

const selectLimit = 64
const draftRequest = 'above-prompt-draft'
const searchableFrom = 9
const track = '#8b8d9829'
const knobs: Record<Mode | 'never', string> = { never: '#8b8d9866', subagent: '#26805a', full: '#26805a' }
const clear = '#00000000'
// Readable on light and dark backgrounds, unlike a bright yellow.
const starColor = '#c27803'

export const modeLabels: Record<Mode | 'never', string> = { never: 'Off', subagent: 'Subagents', full: 'On' }
const shortModeLabels: typeof modeLabels = { ...modeLabels, subagent: 'Sub' }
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
  const els = $.ui.resolve(e)
  const { Box, Button, Select, Text } = els
  const Svg = e.surface !== 'terminal' && 'Svg' in els ? els.Svg : undefined
  const { preferences } = state
  const { mode, model } = state.route
  const isTerminal = e.surface === 'terminal'
  const isDesktop = e.surface === 'desktop'
  const selected = state.models.find(one => one.name === model)
  const value = modelForMode(preferences, 'full')
  const warning = state.routingWarning
  const notice = state.notice || (preferences.enabled ? state.connectionIssue : undefined)
  const heldOff = preferences.enabled && warning?.model === model && (mode !== 'subagent' || warning.worker)

  const entries = state.models.map(one => ({ value: one.name, label: one.displayName ?? one.name, note: modelNote(one), ...serviceOf(one.displayName ?? one.name) }))
  const current = entries.find(one => one.value === value)
  const service = current?.service ?? (value ? '' : entries[0]?.service ?? '')
  const services = [...new Set(entries.map(one => one.service))].map(name => ({ value: name, label: name }))
  if (!service) services.unshift({ value: '', label: 'Service' })
  const pickService = async (name: string) => {
    const candidates = entries.filter(one => one.service === name)
    const target = candidates.find(one => one.short === current?.short) ?? candidates[0]
    if (target && target.value !== value) await actions.setService(name, target.value)
  }

  let models = isDesktop ? entries.filter(one => one.service === service).map(one => ({ value: one.value, label: one.short, note: one.note }))
    : entries.map(({ value, label, note }) => ({ value, label, note }))
  const limit = selectLimit - (current ? 0 : 1)
  if (!isTerminal && models.length > limit) {
    const active = models.find(one => one.value === value)
    models = models.slice(0, limit)
    if (active && !models.includes(active)) models[limit - 1] = active
  }
  if (!value) models.unshift({ value: '', label: 'Select a model', note: '' })
  else if (!current) models.unshift({ value, label: state.models.length ? 'Unavailable model' : 'Loading models', note: '' })

  const efforts = [{ value: 'default', label: 'Default' },
    ...(selected?.efforts ?? []).map(effort => ({ value: effort, label: effortName(effort) }))]
  const effort = preferences.fullEffort && selected?.efforts.includes(preferences.fullEffort) ? preferences.fullEffort : 'default'
  const position = mode === 'off' ? 'never' : mode
  const status = state.isConnected === undefined ? 'checking' : state.isConnected ? 'connected' : 'down'
  const statusLabel = { checking: 'Checking the Router', connected: 'Router connected', down: 'Router not reachable' }[status]
  const statusColor = { checking: 'inactive', connected: 'success', down: 'error' }[status]

  const serviceMenu: Menu = { key: 'service', value: service, options: services, onSelect: pickService }
  const modelMenu: Menu = { key: 'model', value, options: models, searchable: true, onSelect: actions.setModel }
  const effortMenu: Menu = { key: 'reasoning-effort', value: effort, options: efforts, onSelect: actions.setEffort }
  // A favorite of a hidden or removed model stays saved and returns with the model.
  const favorites = entries.flatMap(entry => {
    const one = state.favorites?.find(row => row.model === entry.value)
    return one ? [{ ...one, label: one.effort ? `${entry.label} · ${effortName(one.effort)}` : entry.label }] : []
  }).slice(0, selectLimit - 1)
  const favoriteMenu: Menu = { key: 'favorites', title: 'Favorites', value, options: favorites.map(one => ({ value: one.model, label: one.label })),
    onSelect: async name => {
      const one = favorites.find(row => row.model === name)
      if (one) await actions.setFavorite({ model: one.model, effort: one.effort })
    } }
  const isFavorite = !!value && !!state.favorites?.some(one => one.model === value)
  const star = value ? <Box key="favorite-slot" flexShrink={0}>
    <Button key="favorite" plain label={isFavorite ? 'Remove from favorites' : 'Add to favorites'} onPress={actions.toggleFavorite}>
      <Text color={isFavorite ? starColor : 'inactive'}>{isFavorite ? '★' : '☆'}</Text>
    </Button>
  </Box> : null
  // The native list shows the value as its title, so a first entry carries the name and the check mark moves into the labels.
  const favoriteSelect = (title: string) => <Select key="favorites" value="" onSelect={favoriteMenu.onSelect}
    options={[{ value: '', label: title }, ...favoriteMenu.options.map(one => ({ ...one, label: one.value === value ? `✓ ${one.label}` : one.label }))]} />
  const messages = [
    mode === 'off' && value ? <Text key="off" color="inactive">{OFF}</Text> : null,
    heldOff ? <Text key="held-off" color="warning">{HELD_OFF}</Text> : null,
    notice ? <Text key="notice" color="warning">{notice}</Text> : null
  ]
  const dot = <Box key="status" flexShrink={0}>
    {Svg ? <Svg source={statusDot(status)} alt={statusLabel} width={12} height={12} /> : <Text color={statusColor}>●</Text>}
  </Box>

  if (!isDesktop) {
    const field = (menu: Menu) => (
      <Box key={`${menu.key}-slot`} flexShrink={menu.key === 'model' ? 1 : 0} minWidth={0}>
        {isTerminal ? pickerMenu($, e, state.openMenu, menu, actions.setOpenMenu)
          : <Select key={menu.key} value={menu.value} onSelect={menu.onSelect} options={menu.options} />}
      </Box>
    )
    return (
      <Box key="router-bar" flexDirection="column" paddingX={1}>
        <Box key="controls" flexDirection="row" alignItems={isTerminal ? 'flex-start' : 'center'} columnGap={isTerminal ? 2 : 1}>
          {dot}
          {field(modelMenu)}
          {field(effortMenu)}
          {star}
          {!favorites.length ? null : isTerminal ? field(favoriteMenu) : <Box key="favorites-slot" flexShrink={0}>{favoriteSelect('Favorites')}</Box>}
          <Box key="mode" flexDirection="row" flexShrink={0} columnGap={1}>
            {modes.map(one => (
              <Button key={`mode-${one.value}`} plain label={one.label} onPress={() => actions.setMode(one.value as Mode | 'never')}>
                <Text weight={one.value === position ? 'bold' : undefined} dimColor={one.value !== position}>{one.label}</Text>
              </Button>
            ))}
          </Box>
        </Box>
        {messages}
      </Box>
    )
  }

  // Before the first message the app drops Select and any Svg inside a Button, so new chats get text
  // pickers. Everything else is shared. Flexbox handles the widths; fitBar only picks the short labels
  // or the second row, and the names cut off with an ellipsis after that.
  const isDraft = e.requestId === draftRequest
  const menus = [serviceMenu, modelMenu, effortMenu, ...(favorites.length ? [favoriteMenu] : [])]
  const titles = menus.map(menu => menu.title ?? menu.options.find(one => one.value === menu.value)?.label ?? menu.value)
  const fit = fitBar(titles, Object.values(modeLabels), Object.values(shortModeLabels), e.props.bodyColumns, !isDraft)
  const segmentLabels = fit.isShort ? shortModeLabels : modeLabels
  const favoriteTitle = fit.isShort ? 'Fav' : 'Favorites'
  favoriteMenu.title = favoriteTitle
  const picker = (menu: Menu, part: Menu['part']) =>
    pickerMenu($, e, state.openMenu, { ...menu, part, searchable: menu.options.length > searchableFrom }, actions.setOpenMenu)
  const opened = !isDraft ? -1 : menus.findIndex(menu => menu.key === state.openMenu?.key)
  return (
    <Box key="router-bar" flexDirection="column" paddingX={1}>
      <Box key="controls" flexDirection={fit.isStacked ? 'column' : 'row'} alignItems={fit.isStacked ? 'stretch' : 'center'} columnGap={1} rowGap={1}>
        <Box key="pickers" flexDirection="row" alignItems="center" columnGap={1} flexGrow={1} flexShrink={1} minWidth={0}>
          {dot}
          {menus.map((menu, index) => [menu === favoriteMenu ? star : null,
            <Box key={`${menu.key}-slot`} flexDirection="column" flexShrink={index < 2 ? 1 : 0} minWidth={fit.floors[index]}>
              {isDraft ? picker(menu, 'button') : menu === favoriteMenu ? favoriteSelect(favoriteTitle) : <Select key={menu.key} value={menu.value} onSelect={menu.onSelect} options={menu.options} />}
            </Box>
          ])}
          {favorites.length ? null : star}
        </Box>
        <Box key="mode" flexDirection="row" alignItems="center" flexShrink={0} alignSelf={fit.isStacked ? 'flex-start' : undefined}
          borderStyle="round" borderColor={clear} backgroundColor={track} padding={0}>
          {modes.map(one => {
            const isActive = one.value === position
            return (
              <Button key={`mode-${one.value}`} plain label={one.label} onPress={() => actions.setMode(one.value as Mode | 'never')}>
                <Box flexDirection="row" justifyContent="center" borderStyle="round" borderColor={clear} backgroundColor={isActive ? knobs[one.value as Mode | 'never'] : clear} paddingX={1} paddingY={0}>
                  <Text size="footnote" weight={isActive ? 'semibold' : 'medium'} color={isActive ? '#ffffff' : 'inactive'} wrap="truncate-end">{segmentLabels[one.value as Mode | 'never']}</Text>
                </Box>
              </Button>
            )
          })}
        </Box>
      </Box>
      {opened >= 0 ? <Box key="open-list" paddingTop={1} paddingLeft={fit.starts[opened]}>{picker(menus[opened]!, 'list')}</Box> : null}
      {messages}
    </Box>
  )
}
