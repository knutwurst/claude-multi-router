const columnPixels = 8.8
const chromePixels = 39
const fillerPixels = 7
const filler = '\u2002'
const terminator = '\u00a0'

function characterPixels(character: string) {
  if (" .,·-:;ijlt'|()[]frI".includes(character)) return 4.2
  if ('mwMW'.includes(character)) return 10
  return /[A-Z0-9]/.test(character) ? 7.75 : 8.5
}

const textPixels = (text: string) => [...text].reduce((sum, character) => sum + characterPixels(character), 0)

const buttonPixels = 22
const shortest = 5

// Shortens a draft button's text to the columns it has, since the app never cuts it.
export function shorten(text: string, columns: number) {
  const room = columns * columnPixels - buttonPixels - textPixels(' ▾')
  if (textPixels(text) <= room) return text
  const characters = [...text]
  while (characters.length > shortest && textPixels(characters.join('') + '…') > room) characters.pop()
  return characters.join('') + '…'
}

export function fitLabel(label: string, columns: number) {
  const text = textPixels(label)
  const room = columns * columnPixels - chromePixels - text - characterPixels(' ')
  const count = Math.floor(room / fillerPixels)
  return count > 0 ? label + filler.repeat(count) + terminator : label
}
