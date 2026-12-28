import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { allVisible, buildSeries, formatET, indicators, toggleIndicator } from './series.js'

function load(path) {
  return JSON.parse(readFileSync(new URL(`../../public/data/${path}.json`, import.meta.url)))
}

test('ET formatting follows New York through winter and summer in multiple host time zones', () => {
  const original = process.env.TZ
  try {
    for (const host of ['America/Los_Angeles', 'UTC', 'Asia/Tokyo']) {
      process.env.TZ = host
      assert.equal(formatET(Date.UTC(2026, 0, 2, 14, 30) / 1000), '09:30')
      assert.equal(formatET(Date.UTC(2026, 5, 15, 13, 30) / 1000), '09:30')
    }
  } finally {
    if (original === undefined) delete process.env.TZ
    else process.env.TZ = original
  }
})

test('OHLC, volume colors and all four lines use the requested interval', () => {
  const day = load('days/2026-01-02')
  for (const interval of ['m1', 'm5']) {
    const { candles, volume, lines } = buildSeries(day, interval)
    const bars = day[interval]
    assert.equal(candles.length, interval === 'm1' ? 390 : 78)
    assert.equal(volume.length, candles.length)
    for (const [i, bar] of bars.entries()) {
      assert.deepEqual(candles[i], {
        time: bar.t,
        open: bar.o,
        high: bar.h,
        low: bar.l,
        close: bar.c,
      })
      assert.deepEqual(volume[i], {
        time: bar.t,
        value: bar.v,
        color: bar.c >= bar.o ? '#26a69a66' : '#ef535066',
      })
      for (const key of ['vwap', 'ema9', 'ema21', 'ema50']) {
        assert.deepEqual(lines[key][i], { time: bar.t, value: bar[key] })
      }
    }
  }
})

test('indicators start enabled and toggle independently without mutating shared state', () => {
  assert.deepEqual(allVisible, { vwap: true, ema9: true, ema21: true, ema50: true })
  for (const { key } of indicators) {
    const hidden = toggleIndicator(allVisible, key)
    assert.deepEqual(hidden, { ...allVisible, [key]: false })
    assert.equal(allVisible[key], true)
    assert.deepEqual(toggleIndicator(hidden, key), allVisible)
  }
})

test('a 09:36 retest points to the 09:35 5m candle and the correct 1m candle', () => {
  const day = load('days/2026-01-02')
  assert.equal(formatET(buildSeries(day, 'm1').markers[0].time), '09:36')
  assert.equal(formatET(buildSeries(day, 'm5').markers[0].time), '09:35')
})

test('both intervals on every qualifying day have sorted, aligned ET markers, including ties', () => {
  const { days } = load('manifest')
  for (const summary of days) {
    const day = load(`days/${summary.date}`)
    for (const interval of ['m1', 'm5']) {
      const { markers, candles } = buildSeries(day, interval)
      const retest = markers.find((marker) => marker.id === 'retest')
      const hour = markers.find((marker) => marker.id === 'first-hour')
      assert.equal(markers.length, 2)
      assert.ok(markers[0].time <= markers[1].time)
      for (const marker of markers) {
        assert.ok(
          candles.some((bar) => bar.time === marker.time),
          summary.date,
        )
      }
      assert.equal(hour.time, day.first_hour_end_ts)
      assert.equal(formatET(hour.time), '10:30')
      assert.equal(retest.time, interval === 'm1' ? summary.retest_ts : summary.retest_m5_ts)
      assert.equal(retest.position, summary.side === 'up' ? 'belowBar' : 'aboveBar')
      assert.equal(retest.shape, summary.side === 'up' ? 'arrowUp' : 'arrowDown')
      assert.notEqual(retest.position, hour.position)
    }
  }
})
