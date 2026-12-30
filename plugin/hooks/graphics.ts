const dotColors = { checking: '#8b8d98', connected: '#30a46c', down: '#e5484d' }

export function statusDot(status: keyof typeof dotColors) {
  const color = dotColors[status]
  return `<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">
    <circle cx="6" cy="6" r="6" fill="${color}" opacity=".25"/><circle cx="6" cy="6" r="3.5" fill="${color}"/>
  </svg>`
}

const knobColors = ['#8b8d98', '#3e7bd6', '#2b9a66']

export function sliderSegment(label: string, index: number, isActive: boolean) {
  const width = 78
  const x = -index * width
  const knob = isActive ? `<rect x="2" y="2" width="74" height="24" rx="12" fill="${knobColors[index]}"/>` : ''
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="28" viewBox="0 0 ${width} 28">
    <rect x="${x}" y="0" width="${width * 3}" height="28" rx="14" fill="#8b8d98" fill-opacity=".22"/>${knob}
    <text x="39" y="18.3" text-anchor="middle" font-family="-apple-system, system-ui, sans-serif" font-size="12" font-weight="${isActive ? 600 : 500}" fill="${isActive ? '#ffffff' : '#8b8d98'}">${label}</text>
  </svg>`
}
