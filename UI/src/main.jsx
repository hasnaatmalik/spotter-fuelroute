import { createRoot } from 'react-dom/client'
import 'leaflet/dist/leaflet.css'
import './index.css'
import App from './App.jsx'

// StrictMode is intentionally omitted: react-leaflet v4 is not compatible with
// React 19's double-invocation behavior — it throws "Map container is already
// initialized" on the remount, crashing the tree.
createRoot(document.getElementById('root')).render(<App />)
