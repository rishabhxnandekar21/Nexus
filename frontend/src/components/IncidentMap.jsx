import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

import Notice from './Notice'

const DEFAULT_CENTER = [22.3, 72.6]

export default function IncidentMap({
  points = [],
  hotspots = [],
  selectedId,
  onSelect,
  onRecentre,
  heightClass = 'h-[32rem]',
}) {
  const containerRef = useRef(null)
  const mapRef = useRef(null)
  const layerRef = useRef(null)

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return
    const map = L.map(containerRef.current, {
      center: DEFAULT_CENTER,
      zoom: 7,
      zoomControl: true,
    })
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(map)
    layerRef.current = L.layerGroup().addTo(map)
    mapRef.current = map

    return () => {
      map.remove()
      mapRef.current = null
      layerRef.current = null
    }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    const layer = layerRef.current
    if (!map || !layer) return

    map.invalidateSize()
    layer.clearLayers()
    if (!points.length) return

    const bounds = []
    points.forEach((pt) => {
      const isSelected = Number(selectedId) === Number(pt.id)
      const isCrime = pt.entity_type === 'crime_event'
      const color = isSelected ? '#38bdf8' : isCrime ? '#ef4444' : '#f59e0b'
      const marker = L.circleMarker([pt.latitude, pt.longitude], {
        radius: isSelected ? 10 : isCrime ? 8 : 6,
        color: isSelected ? '#ffffff' : color,
        weight: isSelected ? 3 : 1.5,
        fillColor: color,
        fillOpacity: 0.85,
      })

      const crimeType = pt.attributes?.crime_type ?? pt.attributes?.city ?? pt.entity_type
      marker.bindPopup(
        `<div style="color:#0f172a;font-size:12px;min-width:160px">
          <strong>${pt.name}</strong><br/>
          <span>${pt.entity_type.replace('_', ' ')} · ${crimeType}</span><br/>
          <span style="color:#475569">${pt.agency_code}${pt.source_ref ? ` · ${pt.source_ref}` : ''}</span>
        </div>`,
      )
      marker.on('click', () => onSelect?.(pt.id))
      marker.on('dblclick', () => onRecentre?.(pt.id))
      marker.addTo(layer)
      bounds.push([pt.latitude, pt.longitude])
    })

    if (bounds.length > 0) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 12 })
    }

    hotspots.forEach((h) => {
      if (h.centroid_lat == null || h.centroid_lng == null) return
      const circle = L.circle([h.centroid_lat, h.centroid_lng], {
        radius: 8000,
        color: h.status === 'validated' ? '#10b981' : '#f43f5e',
        weight: 1.5,
        dashArray: '4 4',
        fillColor: h.status === 'validated' ? '#10b981' : '#f43f5e',
        fillOpacity: 0.14,
      })
      circle.bindPopup(
        `<div style="color:#0f172a;font-size:12px"><strong>${h.title}</strong><br/>${h.description}</div>`,
      )
      circle.addTo(layer)
    })
  }, [points, hotspots, selectedId, onSelect, onRecentre])

  return (
    <div>
      {!points.length && (
        <Notice tone="empty" title="No mapped incidents" className={heightClass}>
          No incidents or locations with coordinates match the current filter.
        </Notice>
      )}
      <div
        ref={containerRef}
        className={`${heightClass} w-full overflow-hidden rounded-lg border border-slate-700 bg-slate-900 ${
          !points.length ? 'hidden' : ''
        }`}
      />
      {points.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-slate-400">
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-red-500" />
            Incident / Case
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-amber-500" />
            Location
          </span>
          <span className="text-slate-500">Click pin to inspect · Double-click to centre graph</span>
        </div>
      )}
    </div>
  )
}
