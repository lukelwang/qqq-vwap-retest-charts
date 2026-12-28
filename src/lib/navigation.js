const SIDES = new Set(['up', 'down'])

export function daysForSide(days, side) {
  if (!Array.isArray(days) || !SIDES.has(side)) return []

  return days.filter((day) => day.side === side).sort((a, b) => a.date.localeCompare(b.date))
}

export function boundedIndex(index, length) {
  if (length <= 0) return -1
  return Math.max(0, Math.min(index, length - 1))
}

export function dateIndex(days, date) {
  return days.findIndex((day) => day.date === date)
}

export function formatHash(side, date) {
  return `#${side}/${date}`
}

export function parseHash(hash) {
  const match = /^#(up|down)\/(\d{4}-\d{2}-\d{2})$/.exec(hash)
  if (!match) return null

  const [, side, date] = match
  const parsedDate = new Date(`${date}T00:00:00.000Z`)
  if (!Number.isFinite(parsedDate.getTime()) || parsedDate.toISOString().slice(0, 10) !== date) {
    return null
  }

  return { side, date }
}

export function resolveSelection(days, hash) {
  const selection = parseHash(hash)
  const matchedDay = selection && days.find((day) => day.date === selection.date)
  const side = matchedDay?.side ?? selection?.side ?? 'up'
  const sideDays = daysForSide(days, side)
  const index = matchedDay ? dateIndex(sideDays, matchedDay.date) : 0

  return { side, index: sideDays.length === 0 ? -1 : index }
}

export function navigationStep(event) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return 0

  const tagName = event.target?.tagName?.toLowerCase()
  if (tagName === 'select' || tagName === 'input' || tagName === 'textarea') return 0

  if (event.key === 'ArrowLeft') return -1
  if (event.key === 'ArrowRight') return 1
  return 0
}
