import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
} from 'lightweight-charts'
import { buildSeries, formatET, indicators } from './lib/series'

const font = 'ui-monospace, SFMono-Regular, Consolas, monospace'
const grid = { color: '#1b2637' }
const crosshairLine = { color: '#72819b', labelBackgroundColor: '#354763' }
const upColor = '#26a69a'
const downColor = '#ef5350'

// Keep early retest labels inside the plot even on the very first 5m candle.
function annotations(chart, series, data, retestTime) {
  const hour = data.markers.find((marker) => marker.id === 'first-hour')
  const retest = data.markers.find((marker) => marker.id === 'retest')
  const bar = data.candles.find((candle) => candle.time === retest.time)
  const below = retest.position === 'belowBar'

  const renderer = {
    draw(target) {
      target.useMediaCoordinateSpace(({ context: ctx, mediaSize: { width, height } }) => {
        function label(x, y, text, color) {
          ctx.font = `bold 11px ${font}`
          const w = ctx.measureText(text).width + 12
          const left = Math.max(2, Math.min(x - w / 2, width - w - 2))
          ctx.fillStyle = '#101b2bf2'
          ctx.beginPath()
          ctx.roundRect(left, y - 10, w, 20, 4)
          ctx.fill()
          ctx.fillStyle = color
          ctx.textBaseline = 'middle'
          ctx.fillText(text, left + 6, y)
        }

        const scale = chart.timeScale()
        const end = scale.timeToCoordinate(hour.time)
        if (end !== null && end >= 0 && end < width) {
          ctx.strokeStyle = '#91aaca99'
          ctx.setLineDash([4, 4])
          ctx.beginPath()
          ctx.moveTo(Math.floor(end) + 0.5, 0)
          ctx.lineTo(Math.floor(end) + 0.5, height)
          ctx.stroke()
          label(end, 16, `${formatET(hour.time)} ET`, hour.color)
        }
        const x = scale.timeToCoordinate(retest.time)
        const y = series.priceToCoordinate(below ? bar.low : bar.high)
        if (x !== null && x >= 0 && x < width && y !== null) {
          const offset = Math.max(12, Math.min(scale.options().barSpacing, 30)) * retest.size + 19
          label(x, y + (below ? offset : -offset), `Retest ${retestTime}`, retest.color)
        }
      })
    },
  }
  const views = [{ renderer: () => renderer, zOrder: () => 'top' }]
  return { paneViews: () => views }
}

export default function SessionChart({ day, interval, visible }) {
  const container = useRef(null)
  const lines = useRef({})
  const data = useMemo(() => buildSeries(day, interval), [day, interval])
  const [hovered, setHovered] = useState(null)
  const bar = hovered ?? data.candles.at(-1)

  useLayoutEffect(() => {
    const element = container.current
    const chart = createChart(element, {
      layout: {
        background: { type: ColorType.Solid, color: '#0e1521' },
        textColor: '#9aaac2',
        fontSize: 11,
        fontFamily: font,
      },
      handleScroll: { vertTouchDrag: false },
      grid: { vertLines: grid, horzLines: grid },
      crosshair: { mode: CrosshairMode.Normal, vertLine: crosshairLine, horzLine: crosshairLine },
      rightPriceScale: { borderColor: '#253145', scaleMargins: { top: 0.16, bottom: 0.2 } },
      localization: { timeFormatter: formatET },
      timeScale: {
        borderColor: '#253145',
        timeVisible: true,
        secondsVisible: false,
        minBarSpacing: 0.2,
        tickMarkMaxCharacterLength: 5,
        tickMarkFormatter: formatET,
      },
    })

    const candles = chart.addSeries(CandlestickSeries, {
      upColor,
      downColor,
      wickUpColor: upColor,
      wickDownColor: downColor,
      borderVisible: false,
      priceLineVisible: false,
    })
    candles.setData(data.candles)
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: 'volume',
      priceFormat: { type: 'volume' },
      priceLineVisible: false,
      lastValueVisible: false,
    })
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } })
    volume.setData(data.volume)
    for (const { key, color } of indicators) {
      const line = chart.addSeries(LineSeries, {
        color,
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      })
      line.setData(data.lines[key])
      lines.current[key] = line
    }
    createSeriesMarkers(candles, data.markers)
    candles.attachPrimitive(annotations(chart, candles, data, formatET(day.summary.retest_ts)))

    chart.subscribeCrosshairMove((event) => setHovered(event.seriesData.get(candles)))

    const scale = chart.timeScale()
    const retest = data.markers.find((marker) => marker.id === 'retest')
    const slot = data.candles.findIndex((candle) => candle.time === retest.time)
    function fitSession() {
      scale.fitContent()
      // Reserve space for the arrow when the retest lands at the left edge.
      const count = data.candles.length
      const width = scale.width()
      if (width > 12 && ((slot + 0.5) * width) / count < 12) {
        const padding = Math.ceil((12 * count) / (width - 12))
        scale.setVisibleLogicalRange({ from: -padding, to: count - 1 })
      }
    }
    fitSession()
    const observer = new ResizeObserver(([{ contentRect }]) => {
      chart.resize(contentRect.width, contentRect.height)
      fitSession()
    })
    observer.observe(element)
    return () => {
      observer.disconnect()
      chart.remove()
    }
  }, [data, day.summary.retest_ts])

  useLayoutEffect(() => {
    for (const { key } of indicators) {
      lines.current[key].applyOptions({ visible: visible[key] })
    }
  }, [data, visible])

  return (
    <section className="chart-panel">
      <header>
        <h2>
          {interval === 'm1' ? '1m' : '5m'} <span>· RTH (ET)</span>
        </h2>
        <div className={bar.close >= bar.open ? 'positive' : 'negative'}>
          {['open', 'high', 'low', 'close'].map((field) => (
            <span key={field} data-label={field[0].toUpperCase()}>
              {bar[field].toFixed(2)}
            </span>
          ))}
        </div>
      </header>
      <div className="plot" ref={container} />
    </section>
  )
}
