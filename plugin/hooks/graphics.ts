const dotColors = { checking: '#8b8d98', connected: '#30a46c', down: '#e5484d' }

export function statusDot(status: keyof typeof dotColors) {
  const color = dotColors[status]
  return `<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">
    <circle cx="6" cy="6" r="6" fill="${color}" opacity=".25"/><circle cx="6" cy="6" r="3.5" fill="${color}"/>
  </svg>`
}
