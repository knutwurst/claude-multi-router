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

export function fitLabel(label: string, columns: number) {
  const text = [...label].reduce((sum, character) => sum + characterPixels(character), 0)
  const room = columns * columnPixels - chromePixels - text - characterPixels(' ')
  const count = Math.floor(room / fillerPixels)
  return count > 0 ? label + filler.repeat(count) + terminator : label
}
