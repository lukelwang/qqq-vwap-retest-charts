import { useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import SessionChart from './SessionChart'
import { allVisible, indicators, toggleIndicator } from './lib/series'
import {
  boundedIndex,
  dateIndex,
  daysForSide,
  formatHash,
  navigationStep,
  resolveSelection,
} from './lib/navigation'
import './style.css'

const sides = { up: 'Ride VWAP Up', down: 'Ride VWAP Down' }
const yahooNote =
  'Yahoo fills the late-November and December gap after IBKR. Intermittent cumulative volume readings were repaired. The opening bar retains Yahoo’s reported volume, which may differ from IBKR and affect early VWAP.'

async function loadJSON(path) {
  const response = await fetch(`${import.meta.env.BASE_URL}data/${path}.json`)
  if (!response.ok) throw new Error(`Could not load ${path} (${response.status})`)
  return response.json()
}

// Share in-flight requests with prefetch and allow failed requests to be retried.
const cache = new Map()
function loadDay(date) {
  if (!cache.has(date)) {
    const entry = {}
    entry.request = loadJSON(`days/${date}`)
      .then((day) => {
        entry.day = day
        return day
      })
      .catch((error) => {
        cache.delete(date)
        throw error
      })
    cache.set(date, entry)
  }
  return cache.get(date).request
}

function percent(value) {
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`
}

function Trend({ side }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
      <path
        transform={side === 'down' ? 'translate(0 24) scale(1 -1)' : undefined}
        d="M2 18l7-7 4 4 9-10m-7 0h7v7"
      />
    </svg>
  )
}

function Summary({ day }) {
  const yahoo = day.source === 'Yahoo'
  return (
    <dl className="summary">
      <div>
        <dt>Date</dt>
        <dd>
          {day.date}
          {day.is_half_day && <small>Half Day</small>}
        </dd>
      </div>
      <div>
        <dt>Side</dt>
        <dd>
          <span className={`badge ${day.side}`}>
            <Trend side={day.side} />
            {sides[day.side]}
          </span>
        </dd>
      </div>
      <div>
        <dt>Established</dt>
        <dd>
          {day.established_time_et} <span>ET</span>
        </dd>
      </div>
      <div>
        <dt>Retest</dt>
        <dd>
          {day.retest_time_et} <span>ET</span>
        </dd>
      </div>
      <div>
        <dt>Close vs VWAP</dt>
        <dd className={day.close_vs_vwap_pct >= 0 ? 'positive' : 'negative'}>
          {percent(day.close_vs_vwap_pct)}
        </dd>
      </div>
      <div>
        <dt>Day Return</dt>
        <dd className={day.day_return_pct >= 0 ? 'positive' : 'negative'}>
          {percent(day.day_return_pct)}
        </dd>
      </div>
      <div>
        <dt>Data Source</dt>
        <dd>
          {yahoo ? (
            <span className="badge yahoo" tabIndex={0} aria-describedby="source-note">
              Yahoo ⓘ
              <span id="source-note" role="tooltip">
                {yahooNote}
              </span>
            </span>
          ) : (
            <span className="badge ibkr">IBKR</span>
          )}
        </dd>
      </div>
    </dl>
  )
}

function Charts({ date, visible }) {
  const [day, setDay] = useState(() => cache.get(date)?.day)
  const [error, setError] = useState(null)
  useEffect(() => {
    if (day) return
    let active = true
    loadDay(date).then(
      (result) => {
        if (active) setDay(result)
      },
      (reason) => {
        if (active) setError(reason)
      },
    )
    return () => {
      active = false
    }
  }, [date, day])

  if (error) return <p role="alert">{error.message}</p>
  if (!day) return <p role="status">Loading {date}…</p>
  return (
    <>
      <SessionChart day={day} interval="m1" visible={visible} />
      <SessionChart day={day} interval="m5" visible={visible} />
    </>
  )
}

function Gallery({ days }) {
  const [selection, setSelection] = useState(() => resolveSelection(days, location.hash))
  const [visible, setVisible] = useState(allVisible)
  const { side, index } = selection
  const groups = useMemo(
    () => ({
      up: daysForSide(days, 'up'),
      down: daysForSide(days, 'down'),
    }),
    [days],
  )
  const sessions = groups[side]
  const day = sessions[index]
  const previous = sessions[index - 1]?.date
  const next = sessions[index + 1]?.date

  useEffect(() => {
    function readHash() {
      const selected = resolveSelection(days, location.hash)
      setSelection(selected)
    }
    window.addEventListener('hashchange', readHash)
    return () => window.removeEventListener('hashchange', readHash)
  }, [days])

  useEffect(() => {
    const hash = formatHash(side, day.date)
    if (location.hash !== hash) history.replaceState(null, '', hash)
  }, [selection, day.date])

  useEffect(() => {
    for (const date of [previous, next]) {
      if (date) loadDay(date).catch(() => {}) // Retry on demand.
    }
  }, [previous, next])

  function jump(target) {
    const selected = sessions[boundedIndex(target, sessions.length)]
    location.hash = formatHash(side, selected.date)
  }

  useEffect(() => {
    function onKey(event) {
      const step = navigationStep(event)
      if (!step) return
      event.preventDefault()
      jump(index + step)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  return (
    <main>
      <header className="topbar">
        <h1>
          <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true">
            <path d="M9 13v14m8-20v17m8-20v16" />
            <path strokeWidth="5" d="M9 18v5m8-11v7m8-10v5" />
          </svg>
          2026 QQQ First-Hour VWAP Retest
        </h1>
        <nav aria-label="VWAP direction">
          {Object.entries(sides).map(([key, label]) => (
            <button
              key={key}
              className={key}
              aria-pressed={key === side}
              onClick={() => {
                if (key !== side) location.hash = formatHash(key, groups[key][0].date)
              }}
            >
              <Trend side={key} />
              {label} ({groups[key].length})
            </button>
          ))}
        </nav>
      </header>

      <div className="toolbar">
        <div className="picker">
          <label>
            <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="3" y="5" width="18" height="16" rx="3" />
              <path d="M7 3v4m10-4v4M3 11h18" />
            </svg>
            <select
              aria-label="Session date, retest time and day return"
              value={day.date}
              onChange={(event) => jump(dateIndex(sessions, event.target.value))}
            >
              {sessions.map((item) => (
                <option key={item.date} value={item.date}>
                  {item.date} · {item.retest_time_et} ET · {percent(item.day_return_pct)}
                </option>
              ))}
            </select>
          </label>
          <span className="counter">
            {index + 1} / {sessions.length} · {day.date}
          </span>
        </div>
        <div className="indicators">
          {indicators.map(({ key, label, color }) => (
            <button
              key={key}
              style={{ '--line': color }}
              aria-pressed={visible[key]}
              onClick={() => setVisible((current) => toggleIndicator(current, key))}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <Summary day={day} />
      <div className="gallery">
        <button className="prev" disabled={!previous} onClick={() => jump(index - 1)}>
          <b>‹</b> Prev
        </button>
        <div className="charts">
          <Charts key={day.date} date={day.date} visible={visible} />
        </div>
        <button className="next" disabled={!next} onClick={() => jump(index + 1)}>
          Next <b>›</b>
        </button>
      </div>
      <footer>
        <span>
          <kbd>←</kbd> <kbd>→</kbd> Browse sessions
        </span>
        <a href="https://www.tradingview.com/">
          TradingView Lightweight Charts™ © 2026 TradingView, Inc.
        </a>
      </footer>
    </main>
  )
}

const root = createRoot(document.getElementById('root'))
root.render(<p role="status">Loading sessions…</p>)
loadJSON('manifest').then(
  (manifest) => root.render(<Gallery days={manifest.days} />),
  (error) => root.render(<p role="alert">{error.message}</p>),
)
