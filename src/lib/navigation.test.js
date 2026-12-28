import assert from 'node:assert/strict'
import test from 'node:test'

import {
  boundedIndex,
  dateIndex,
  daysForSide,
  formatHash,
  navigationStep,
  parseHash,
  resolveSelection,
} from './navigation.js'

const days = [
  { date: '2026-01-03', side: 'up' },
  { date: '2026-01-02', side: 'down' },
  { date: '2026-01-01', side: 'up' },
]

test('daysForSide returns matching days in chronological order', () => {
  assert.deepEqual(daysForSide(days, 'up'), [days[2], days[0]])
  assert.deepEqual(daysForSide(days, 'down'), [days[1]])
  assert.deepEqual(daysForSide(days, 'other'), [])
})

test('boundedIndex clamps to valid bounds and represents an empty list', () => {
  assert.equal(boundedIndex(-3, 4), 0)
  assert.equal(boundedIndex(2, 4), 2)
  assert.equal(boundedIndex(8, 4), 3)
  assert.equal(boundedIndex(0, 0), -1)
})

test('dateIndex returns the matching index or -1', () => {
  assert.equal(dateIndex(days, '2026-01-02'), 1)
  assert.equal(dateIndex(days, '2026-01-04'), -1)
})

test('formatHash and parseHash round trip valid selections', () => {
  const hash = formatHash('up', '2026-01-03')
  assert.equal(hash, '#up/2026-01-03')
  assert.deepEqual(parseHash(hash), { side: 'up', date: '2026-01-03' })
  assert.deepEqual(parseHash('#down/2026-01-02'), {
    side: 'down',
    date: '2026-01-02',
  })
})

test('parseHash rejects malformed sides and dates', () => {
  for (const hash of [
    '',
    'up/2026-01-02',
    '#left/2026-01-02',
    '#up/2026-1-02',
    '#down/2026-02-30',
    '#down/2026-99-02',
    '#up/2026-01-02/extra',
  ]) {
    assert.equal(parseHash(hash), null, hash)
  }
})

test("resolveSelection honors the date's actual side and falls back cleanly", () => {
  assert.deepEqual(resolveSelection(days, '#up/2026-01-02'), {
    side: 'down',
    index: 0,
  })
  assert.deepEqual(resolveSelection(days, '#down/2026-01-04'), {
    side: 'down',
    index: 0,
  })
  assert.deepEqual(resolveSelection(days, '#bad'), { side: 'up', index: 0 })
  assert.deepEqual(resolveSelection([], '#up/2026-01-01'), {
    side: 'up',
    index: -1,
  })
})

test('navigationStep maps arrow keys and ignores controls and modifiers', () => {
  assert.equal(navigationStep({ key: 'ArrowLeft' }), -1)
  assert.equal(navigationStep({ key: 'ArrowRight' }), 1)
  assert.equal(navigationStep({ key: 'Home' }), 0)

  for (const tagName of ['INPUT', 'textarea', 'Select']) {
    assert.equal(navigationStep({ key: 'ArrowLeft', target: { tagName } }), 0)
  }
  for (const modifier of ['altKey', 'ctrlKey', 'metaKey', 'shiftKey']) {
    assert.equal(navigationStep({ key: 'ArrowRight', [modifier]: true }), 0)
  }
})
