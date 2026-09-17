import { MapContainer, TileLayer, CircleMarker, Tooltip, Polyline } from 'react-leaflet'
import type { StationLive } from '../lib/types'

// Leaflet takes plain colour values, not Tailwind classes -- these mirror the
// palette in tailwind.config.js exactly.
const HEX: Record<string, string> = {
  Normal: '#15803d', Suspicious: '#d97706', High: '#c2410c', Critical: '#b91c1c',
}

// Cluster membership is fixed by the spec; drawing it makes the spatial argument
// legible -- a judge can see which stations vouch for each other, and that
// Bhopal, Kolkata and Chennai have nobody to vouch for them.
const CLUSTER_LINKS: [string, string][] = [
  ['DEL', 'JAI'], ['DEL', 'CHD'], ['JAI', 'CHD'], ['BOM', 'PNQ'],
]

export default function StationMap({ stations, health, selected, onSelect }: {
  stations: StationLive[]
  health: Record<string, number>
  selected: string | null
  onSelect: (id: string) => void
}) {
  const byId = Object.fromEntries(stations.map((s) => [s.station_id, s]))

  return (
    <MapContainer
      center={[22.5, 79]} zoom={5} minZoom={4} maxZoom={8}
      className="h-full w-full rounded-2xl"
      scrollWheelZoom
    >
      {/* Esri's light grey canvas: keyless, and muted enough for the
          govt/scientific palette. CARTO's basemaps now watermark every tile
          with "API KEY REQUIRED", and OSM standard tiles are far too colourful
          to sit under severity-coded markers. */}
      <TileLayer
        attribution='Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ'
        url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"
      />

      {CLUSTER_LINKS.map(([a, b]) =>
        byId[a] && byId[b] ? (
          <Polyline key={`${a}-${b}`}
            positions={[[byId[a].lat, byId[a].lng], [byId[b].lat, byId[b].lng]]}
            pathOptions={{ color: '#64748b', weight: 1.5, dashArray: '4 4',
                           opacity: 0.8 }} />
        ) : null,
      )}

      {stations.map((s) => {
        const isSel = s.station_id === selected
        const severityClass = s.severity === 'Critical' ? 'map-dot-critical' :
                              s.severity === 'High' ? 'map-dot-high' :
                              s.severity === 'Suspicious' ? 'map-dot-suspicious' : ''

        return (
          <CircleMarker
            key={s.station_id}
            center={[s.lat, s.lng]}
            radius={isSel ? 14 : 9}
            pathOptions={{
              className: `map-dot ${severityClass}`,
              color: isSel ? '#3b82f6' : '#ffffff', // Use accent color for selected
              weight: isSel ? 3 : 2,
              fillColor: HEX[s.severity] ?? HEX.Normal,
              // A station still filling its window has no trustworthy score
              // yet; show it muted rather than asserting a severity.
              fillOpacity: s.warming_up ? 0.25 : 0.9,
            }}
            eventHandlers={{
              click: () => onSelect(s.station_id),
              mouseover: (e) => {
                const layer = e.target;
                layer.setRadius(14); // Enlarge on hover for interactivity
              },
              mouseout: (e) => {
                const layer = e.target;
                layer.setRadius(isSel ? 14 : 9); // Reset radius
              }
            }}
          >
            <Tooltip direction="top" offset={[0, -6]} className="custom-tooltip">
              <div className="text-xs">
                <div className="font-bold text-slate-900 mb-0.5">{s.name}</div>
                <div className="font-medium text-slate-700">
                  {s.warming_up ? 'warming up' : `${s.severity} · score ${s.final_score.toFixed(2)}`}
                </div>
                <div className="text-[10px] font-semibold text-slate-400 mt-1 uppercase tracking-wider">
                  health {(health[s.station_id] ?? 100).toFixed(0)}
                </div>
              </div>
            </Tooltip>
          </CircleMarker>
        )
      })}
    </MapContainer>
  )
}
