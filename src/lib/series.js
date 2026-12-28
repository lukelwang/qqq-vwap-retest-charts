const eastern = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})

export function formatET(seconds) {
  return eastern.format(seconds * 1000)
}

export const indicators = [
  { key: 'vwap', label: 'VWAP', color: '#E040FB' },
  { key: 'ema9', label: 'EMA 9', color: '#2962FF' },
  { key: 'ema21', label: 'EMA 21', color: '#FF6D00' },
  { key: 'ema50', label: 'EMA 50', color: '#FFD600' },
]

export const allVisible = Object.fromEntries(indicators.map(({ key }) => [key, true]))

export function toggleIndicator(visible, key) {
  return { ...visible, [key]: !visible[key] }
}

export function buildSeries(day, interval) {
  const bars = day[interval]
  const { summary } = day
  const up = summary.side === 'up'
  const markers = [
    {
      id: 'first-hour',
      time: day.first_hour_end_ts,
      color: '#9fb8d8',
      position: up ? 'aboveBar' : 'belowBar',
      shape: 'circle',
      size: 0.6,
    },
    {
      id: 'retest',
      time: interval === 'm1' ? summary.retest_ts : summary.retest_m5_ts,
      color: up ? '#43e5af' : '#ff8187',
      position: up ? 'belowBar' : 'aboveBar',
      shape: up ? 'arrowUp' : 'arrowDown',
      size: 1.4,
    },
  ].sort((a, b) => a.time - b.time)

  return {
    candles: bars.map(({ t, o, h, l, c }) => ({
      time: t,
      open: o,
      high: h,
      low: l,
      close: c,
    })),
    volume: bars.map(({ t, v, c, o }) => ({
      time: t,
      value: v,
      color: c >= o ? '#26a69a66' : '#ef535066',
    })),
    lines: Object.fromEntries(
      indicators.map(({ key }) => [key, bars.map((bar) => ({ time: bar.t, value: bar[key] }))]),
    ),
    markers,
  }
}
