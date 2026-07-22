import { useState, useEffect } from 'react'
import { MapContainer, TileLayer, Polyline, Marker, Popup, useMap } from 'react-leaflet'
import L from 'leaflet'
import polyline from '@mapbox/polyline'
import { MapPin, Navigation, Fuel, DollarSign, Loader2, AlertCircle } from 'lucide-react'
import './App.css'

// Vite doesn't bundle Leaflet's marker PNGs automatically — import them so
// the asset pipeline picks them up and the default icons actually resolve.
import markerIcon from 'leaflet/dist/images/marker-icon.png'
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png'
import markerShadow from 'leaflet/dist/images/marker-shadow.png'

delete L.Icon.Default.prototype._getIconUrl
L.Icon.Default.mergeOptions({ iconUrl: markerIcon, iconRetinaUrl: markerIcon2x, shadowUrl: markerShadow })

function MapBounds({ positions }) {
  const map = useMap()
  useEffect(() => {
    if (positions.length) map.fitBounds(L.latLngBounds(positions), { padding: [50, 50] })
  }, [positions, map])
  return null
}

function StopCard({ stop, index, total }) {
  return (
    <div className="stop-card">
      <div className="stop-header">
        <span className="stop-badge">{index + 1} / {total}</span>
        <span className="stop-price">${stop.price.toFixed(3)}<span className="stop-per-gal">/gal</span></span>
      </div>
      <p className="stop-name">{stop.name}</p>
      <p className="stop-location">{stop.city}, {stop.state}</p>
      <p className="stop-address">{stop.address}</p>
    </div>
  )
}

export default function App() {
  const [start, setStart]       = useState('Austin, TX')
  const [finish, setFinish]     = useState('Chicago, IL')
  const [loading, setLoading]   = useState(false)
  const [routeData, setRouteData] = useState(null)
  const [error, setError]       = useState(null)

  const handleSearch = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError(null)
    setRouteData(null)

    try {
      const res = await fetch('/api/route/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ start, finish }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.error || 'Request failed')
      data.decoded = polyline.decode(data.route_geometry)
      setRouteData(data)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="sidebar-top">
          <div className="brand">
            <Fuel size={20} />
            <span>FuelRoute</span>
          </div>

          <form onSubmit={handleSearch} className="search-form">
            <label className="field-label">Start</label>
            <div className="field">
              <MapPin size={15} className="field-icon" />
              <input
                value={start}
                onChange={e => setStart(e.target.value)}
                placeholder="Austin, TX"
                disabled={loading}
              />
            </div>

            <label className="field-label" style={{ marginTop: '12px' }}>Destination</label>
            <div className="field">
              <Navigation size={15} className="field-icon" />
              <input
                value={finish}
                onChange={e => setFinish(e.target.value)}
                placeholder="Chicago, IL"
                disabled={loading}
              />
            </div>

            <button type="submit" className="btn-search" disabled={loading}>
              {loading
                ? <><Loader2 size={15} className="spin" /> Calculating…</>
                : <><Navigation size={15} /> Find Route</>}
            </button>
          </form>

          {error && (
            <div className="error-msg">
              <AlertCircle size={14} />
              {error}
            </div>
          )}
        </div>

        {routeData && (
          <div className="results">
            <div className="summary">
              <div className="summary-stat">
                <DollarSign size={14} className="stat-icon" />
                <div>
                  <p className="stat-value">${routeData.total_fuel_cost.toFixed(2)}</p>
                  <p className="stat-label">Total Fuel Cost</p>
                </div>
              </div>
              <div className="summary-stat">
                <Navigation size={14} className="stat-icon" />
                <div>
                  <p className="stat-value">{routeData.total_distance_miles.toLocaleString()} mi</p>
                  <p className="stat-label">Total Distance</p>
                </div>
              </div>
            </div>

            <p className="stops-heading">
              {routeData.stops.length} fuel stop{routeData.stops.length !== 1 ? 's' : ''}
            </p>

            <div className="stops-list">
              {routeData.stops.length === 0
                ? <p className="no-stops">Destination is within one tank — no stops needed.</p>
                : routeData.stops.map((stop, i) => (
                    <StopCard key={i} stop={stop} index={i} total={routeData.stops.length} />
                  ))
              }
            </div>
          </div>
        )}
      </aside>

      <main className="map-pane">
        <MapContainer center={[39.5, -98.35]} zoom={4} className="map" zoomControl={false}>
          <TileLayer
            url="https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png"
            attribution="© OpenStreetMap contributors © CARTO"
            subdomains="abcd"
            maxZoom={19}
          />
          {routeData?.decoded && (
            <>
              <MapBounds positions={routeData.decoded} />
              <Polyline positions={routeData.decoded} pathOptions={{ color: 'var(--primary)', weight: 4 }} />
              {routeData.stops.map((stop, i) => (
                <Marker key={i} position={[stop.lat, stop.lon]}>
                  <Popup>
                    <strong>{stop.name}</strong><br />
                    {stop.address}<br />
                    {stop.city}, {stop.state}<br />
                    <span style={{ color: 'var(--primary)', fontWeight: 600 }}>
                      ${stop.price.toFixed(3)} / gal
                    </span>
                  </Popup>
                </Marker>
              ))}
            </>
          )}
        </MapContainer>
      </main>
    </div>
  )
}
