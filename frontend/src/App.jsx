import { useCallback, useState } from 'react'
import MapView from './MapView'
import { planTrip } from './api'
import { COLORS, LABELS } from './levels'

const pad = (n) => String(n).padStart(2, '0')
function defaultDeparture() {
  const d = new Date(Date.now() + 3600e3)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`
}
const fmt = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
const hm = (h) => `${Math.floor(h)} h ${Math.round((h % 1) * 60)} min`
const Badge = ({ level }) => <span className="badge" style={{ background: COLORS[level], color: level === 1 ? '#222' : '#fff' }}>{LABELS[level]}</span>

export default function App() {
  const [form, setForm] = useState({ origin: 'Chicago, IL', destination: 'Indianapolis, IN', departure: defaultDeparture(), load_lb: 28000, interval_mi: 25 })
  const [result, setResult] = useState(null)
  const [selected, setSelected] = useState(null)
  const [hour, setHour] = useState(0)
  const [useEta, setUseEta] = useState(true)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  const onSelect = useCallback((id) => setSelected(id), [])

  async function submit(e) {
    e.preventDefault()
    setLoading(true); setError('')
    try {
      const data = await planTrip({ ...form, departure: new Date(form.departure).toISOString(), load_lb: Number(form.load_lb), interval_mi: Number(form.interval_mi) })
      setResult(data); setSelected(data.recommended_id); setHour(0); setUseEta(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const route = result?.routes.find((r) => r.id === selected)
  const sliderTime = result && new Date(new Date(result.departure).getTime() + hour * 3600e3).toISOString()

  return (
    <div className="app">
      <aside className="side">
        <h1>RouteWise</h1>
        <p className="sub">Weather-aware truck routing</p>
        <form onSubmit={submit}>
          <label>Origin<input value={form.origin} onChange={set('origin')} required /></label>
          <label>Destination<input value={form.destination} onChange={set('destination')} required /></label>
          <label>Departure date &amp; time<input type="datetime-local" value={form.departure} onChange={set('departure')} required /></label>
          <label>Load weight (lb)<input type="number" min="0" max="150000" value={form.load_lb} onChange={set('load_lb')} required /></label>
          <label>Checkpoint interval
            <select value={form.interval_mi} onChange={set('interval_mi')}>
              <option value={10}>Every 10 miles</option><option value={25}>Every 25 miles</option><option value={50}>Every 50 miles</option>
            </select>
          </label>
          <button disabled={loading}>{loading ? 'Finding routes…' : 'Find safest routes'}</button>
        </form>
        {error && <div className="error" role="alert">{error}</div>}

        {result && (
          <section>
            <h2>Routes</h2>
            <div className="reco"><b>Recommended: {result.routes.find((r) => r.recommended).name}</b><br />{result.recommendation.headline}: {result.recommendation.detail}</div>
            {result.notes.map((n) => <div key={n} className="warn">{n}</div>)}
            {[...result.routes].sort((a, b) => a.rank - b.rank).map((r) => (
              <button key={r.id} className={`card ${r.id === selected ? 'on' : ''}`} onClick={() => setSelected(r.id)}>
                <div className="row"><b>{r.name}</b>{r.recommended && <span className="best">Recommended</span>}<span className="muted">#{r.rank}</span></div>
                <div className="muted">{r.distance_mi} mi · {hm(r.duration_h)}</div>
                <div className="stats">
                  <span>No Travel <b>{r.summary.no_travel_miles.toFixed(0)}</b> mi</span>
                  <span>Severe <b>{r.summary.severe_miles.toFixed(0)}</b> mi</span>
                  <span>High <b>{r.summary.high_miles.toFixed(0)}</b> mi</span>
                  <span>Avg risk <b>{r.summary.avg_risk.toFixed(2)}</b>/4</span>
                </div>
              </button>
            ))}
          </section>
        )}
      </aside>

      <main className="main">
        <MapView routes={result?.routes || []} selectedId={selected} onSelect={onSelect} hour={hour} useEta={useEta} />
        {!result && <div className="hint">Enter your trip and press “Find safest routes” to compare 3 routes with weather risk.</div>}
        {result && (
          <>
            <div className="slider">
              <label className="inline"><input type="checkbox" checked={useEta} onChange={(e) => setUseEta(e.target.checked)} /> Show weather at truck arrival time (ETA)</label>
              <div className={useEta ? 'dim' : ''}>
                <input type="range" min="0" max={result.forecast_hours} value={hour} disabled={useEta} onChange={(e) => setHour(+e.target.value)} />
                <span>+{hour} h · {fmt(sliderTime)}</span>
              </div>
              <div className="legend">{LABELS.map((l, i) => <span key={l}><i style={{ background: COLORS[i] }} />{l}</span>)}</div>
            </div>
            <div className="tablewrap">
              <h2>{route.name} checkpoints</h2>
              <table>
                <thead><tr><th>Mile</th><th>ETA</th><th>Wind (mph)</th><th>Rain (in/hr)</th><th>Snow (in/hr)</th><th>Temp</th><th>Risk</th><th>Note</th></tr></thead>
                <tbody>
                  {route.checkpoints.map((c) => (
                    <tr key={c.index}>
                      <td>{c.mile}</td><td>{fmt(c.eta)}</td><td>{c.weather.wind_mph}</td><td>{c.weather.rain_in_hr}</td><td>{c.weather.snow_in_hr}</td><td>{c.weather.temp_f}°F</td>
                      <td><Badge level={c.risk.level} /></td><td className="muted">{c.risk.reasons[0] || ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </main>
    </div>
  )
}
