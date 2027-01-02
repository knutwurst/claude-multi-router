const columnPixels = 8.8
const gapPixels = columnPixels
const dotPixels = 12
const caretPixels = 22
// A native dropdown adds its padding, a gap and a larger caret.
const selectPixels = 36
const segmentPixels = 20
const starPixels = 24
const footnoteScale = 0.88
const reserve = 1.04
// A name keeps at least this much room, so short names never get cut.
const shortestName = 60

function characterPixels(character: string) {
  if (" .,·-:;ijlt'|()[]frI".includes(character)) return 4.2
  if ('mwMW'.includes(character)) return 10
  return /[A-Z0-9]/.test(character) ? 7.75 : 8.5
}

const textPixels = (text: string) => [...text].reduce((sum, character) => sum + characterPixels(character), 0)
const total = (values: number[]) => values.reduce((sum, value) => sum + value, 0)

// Picks the layout for the width. The titles are service, model and effort; service and model may shrink.
// The star and the optional favorites menu follow them.
export function fitBar(titles: string[], labels: string[], shortLabels: string[], columns: number, isNative: boolean) {
  const chrome = isNative ? selectPixels : caretPixels
  const room = columns * columnPixels
  const names = titles.map(title => textPixels(title) + chrome)
  const pickers = (widths: number[]) => dotPixels + starPixels + gapPixels + total(widths) + gapPixels * widths.length
  const modes = (texts: string[]) => gapPixels + total(texts.map(text => textPixels(text) * footnoteScale + segmentPixels))
  const isShort = (pickers(names) + modes(labels)) * reserve > room
  const shrunk = names.map((width, index) => index < 2 ? Math.min(width, shortestName + chrome) : index === 3 ? textPixels('Fav') + chrome : width)
  const isStacked = isShort && pickers(shrunk) + modes(shortLabels) > room
  const floors = shrunk.map(width => Math.round(width / columnPixels * 10) / 10)
  const starts = names.map((_, index) => Math.max(0, Math.min(columns - 24, Math.round((pickers(names.slice(0, index)) - (index < 3 ? starPixels + gapPixels : 0)) / columnPixels))))
  return { isShort: isShort && !(isStacked && modes(labels) < room), isStacked, floors, starts }
}
