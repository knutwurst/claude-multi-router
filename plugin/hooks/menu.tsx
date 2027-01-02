import type { EngineInterface, RenderInput } from 'claude-code'
import type { OpenMenu } from '../types'

export type Menu = {
  key: string
  label?: string
  /** Shown on the button instead of the selected option. */
  title?: string
  part?: 'button' | 'list'
  value: string
  options: { value: string; label: string; note?: string }[]
  searchable?: boolean
  onSelect: (value: string) => Promise<void>
}

function matches(option: Menu['options'][number], query: string): boolean {
  const text = `${option.label} ${option.value}`.toLowerCase()
  return query.toLowerCase().trim().split(/\s+/).every(term => text.includes(term))
}

function soleMatch(options: Menu['options'], query: string) {
  const id = query.trim().toLowerCase()
  if (!id) return undefined
  if (options.length === 1) return options[0]
  const exact = options.filter(option => option.value.toLowerCase() === id)
  return exact.length === 1 ? exact[0] : undefined
}

export function pickerMenu($: EngineInterface, e: RenderInput<'AbovePrompt' | 'Pane'>, open: OpenMenu | undefined, menu: Menu, setOpen: (open: OpenMenu) => Promise<void>) {
  const { Box, Button, Input, Text } = $.ui.resolve(e)
  const { key, label, value, onSelect } = menu
  const selectedLabel = menu.options.find(one => one.value === value)?.label ?? value
  const title = menu.title ?? [label, selectedLabel].filter(Boolean).join(': ')
  const isOpen = open?.key === key
  const query = isOpen ? open.query ?? '' : ''
  const choices = menu.options.filter(one => one.value)
  const options = isOpen && query.trim() ? choices.filter(one => matches(one, query)) : choices
  const virtual = isOpen && menu.searchable && options.length > 128
  const viewport = Math.ceil(e.props.scroll?.bodyRows || (e.component === 'AbovePrompt' ? e.props.maxRows : 12))
  const offset = Math.floor(e.props.scroll?.offset ?? 0)
  const overscan = 16
  const first = virtual ? Math.max(0, Math.min(offset - overscan, options.length - viewport - overscan)) : 0
  const end = virtual ? Math.min(options.length, first + viewport + 2 * overscan) : options.length
  const pick = (choice: string) => async () => {
    await setOpen(null)
    await onSelect(choice)
  }
  // Desktop drops leading spaces, so its lists indent with fixed-width ones.
  const indent = menu.part === 'list' ? '\u2003\u2005' : '  '
  const button = (one: Menu['options'][number]) => (
    <Button key={`${key}-option-${one.value}`} plain label={`${one.value === value ? '✓ ' : indent}${one.label}${one.note ? ` (${one.note})` : ''}`} onPress={pick(one.value)} />
  )
  const list = () => (
    <Box key={`${key}-list`} flexDirection="column" flexShrink={0} paddingX={1}>
      {menu.searchable ? <Input key={`${key}-search`} placeholder={'Search models'} value={query} autoFocus submitLabel=""
        onInput={query => setOpen({ key, query })}
        onSubmit={text => {
          const found = menu.options.filter(one => matches(one, text))
          const choice = soleMatch(found, text)
          return choice ? pick(choice.value)() : setOpen({ key, query: text })
        }} /> : null}
      {options.length === 0 ? <Text dimColor>{'No models found'}</Text> : virtual ? (
        <Box key={`${key}-results`} flexDirection="column" alignItems="flex-start" flexShrink={0}>
          {first > 0 ? <Box key="before" height={first} flexShrink={0} /> : null}
          {options.slice(first, end).map(one => (
            <Box key={`row-${one.value}`} height={1} flexShrink={0}>{button(one)}</Box>
          ))}
          {end < options.length ? <Box key="after" height={options.length - end} flexShrink={0} /> : null}
        </Box>
      ) : options.map(button)}
    </Box>
  )
  if (menu.part === 'list') return list()
  if (menu.part === 'button') return (
    <Button key={key} plain label={title} onPress={() => setOpen(isOpen ? null : { key })}>
      <Box flexDirection="row" alignItems="center" columnGap="xs" minWidth={0} paddingX="xs">
        <Text wrap="truncate-end">{title}</Text>
        <Box flexShrink={0}><Text dimColor>{isOpen ? '▴' : '▾'}</Text></Box>
      </Box>
    </Button>
  )
  return (
    <Box key={`${key}-menu`} flexDirection="column" alignItems="flex-start">
      {e.component === 'Pane' ? <Text weight="bold">{label}  <Text dimColor>{'↑↓ move · Enter select · Esc close'}</Text></Text> :
        <Button key={key} plain label={`${title}${isOpen ? ' ▴' : ' ▾'}`}
          onPress={() => setOpen(isOpen ? null : { key })} />}
      {isOpen ? list() : null}
    </Box>
  )
}
