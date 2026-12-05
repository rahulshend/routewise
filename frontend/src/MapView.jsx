import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { COLORS, LABELS, blend } from './levels'

const SUBSTEPS = 4 // heat segments per checkpoint gap, for a smooth fade
const fmt = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export default function MapView({ routes, selectedId, onSelect, hour, useEta }) {
  const box = useRef(null)
  const map = useRef(null)
  const layers = useRef({ heat: [], roads: L.layerGroup() })

  useEffect(() => {
    map.current = L.map(box.current, { preferCanvas: true }).setView([39.5, -98.35], 4)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors', maxZoom: 18,
    }).addTo(map.current)
    map.current.createPane('heat').style.zIndex = 350 // CSS blurs this pane
    layers.current.roads.addTo(map.current)
    return () => map.current.remove()
  }, [])

  // Build the heat corridor once per result.
  useEffect(() => {
    const m = map.current
    layers.current.heat.forEach((s) => s.line.remove())
    layers.current.heat = []
    routes.forEach((route) => {
      const cps = route.checkpoints
      for (let i = 0; i < cps.length - 1; i++) {
        for (let k = 0; k < SUBSTEPS; k++) {
          const t0 = k / SUBSTEPS, t1 = (k + 1) / SUBSTEPS
          const at = (t) => [cps[i].lat + (cps[i + 1].lat - cps[i].lat) * t, cps[i].lon + (cps[i + 1].lon - cps[i].lon) * t]
          const line = L.polyline([at(t0), at(t1)], { pane: 'heat', weight: 26, opacity: 0.55, lineCap: 'round', interactive: false }).addTo(m)
          layers.current.heat.push({ line, route, i, t: (t0 + t1) / 2 })
        }
      }
    })
    if (routes.length) {
      const all = L.latLngBounds(routes.flatMap((r) => r.geometry))
      m.fitBounds(all, { padding: [30, 30] })
    }
  }, [routes])

  // Recolour on slider moves (no rebuilding, so it stays smooth).
  useEffect(() => {
    const level = (route, i) => (useEta ? route.checkpoints[i].risk.level : route.checkpoints[i].forecast[hour])
    layers.current.heat.forEach(({ line, route, i, t }) => {
      const a = level(route, i), b = level(route, i + 1)
      line.setStyle({ color: blend(a + (b - a) * t) })
    })
  }, [routes, hour, useEta])

  // Roads and checkpoint markers.
  useEffect(() => {
    const g = layers.current.roads.clearLayers()
    routes.forEach((route) => {
      const active = route.id === selectedId
      L.polyline(route.geometry, {
        color: active ? '#1d4ed8' : '#64748b', weight: active ? 5 : 3, opacity: active ? 0.95 : 0.7,
        dashArray: active ? null : '6 6',
      }).on('click', () => onSelect(route.id)).bindTooltip(`${route.name} · ${route.distance_mi} mi`, { sticky: true }).addTo(g)
    })
    const sel = routes.find((r) => r.id === selectedId)
    sel?.checkpoints.forEach((c) => {
      L.circleMarker([c.lat, c.lon], { radius: 7, color: '#0f172a', weight: 2, fillColor: COLORS[c.risk.level], fillOpacity: 1 })
        .bindPopup(`<b>Mile ${c.mile}</b><br>ETA ${fmt(c.eta)}<br>${LABELS[c.risk.level]} risk<br>Wind ${c.weather.wind_mph} mph<br>Rain ${c.weather.rain_in_hr} in/hr<br>Snow ${c.weather.snow_in_hr} in/hr`)
        .addTo(g)
    })
  }, [routes, selectedId, onSelect])

  return <div ref={box} className="map" />
}
