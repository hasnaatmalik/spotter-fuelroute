# Fuel Route Optimizer

Given a start and finish location anywhere in the US, this API finds the cheapest places to fuel up along the route, returns the full route geometry, and tells you exactly how much you'll spend on gas — all in one POST request.

---

## How it works

### Data model & loading

There's a single `FuelStation` model that stores everything from the company-provided `fuel-prices-for-be-assessment.csv`: station name, address, city, state, rack ID, retail price, and coordinates. Coordinates don't come from the CSV — they're resolved at load time by matching each station's city and state against a bundled `us_cities.csv` file (SimpleMaps US cities dataset, ~29k entries). That lookup is a plain in-memory dict: zero external API calls during data loading.

Load the data with:
```
python manage.py load_fuel_data
```

### The logic engine

1. **Geocode** the start and finish locations using Nominatim (OpenStreetMap). Results are cached in-process so repeated or overlapping location strings never re-hit the geocoder.
2. **Route** — one call to OSRM's public routing API. The response includes a full encoded polyline geometry (for rendering on any map) and the total driving distance in meters. That's the only routing call made, ever.
3. **Optimise** — decode the polyline into lat/lon points, build a KD-tree over those points to find every fuel station within 5 miles of the route, then walk forward greedily: at each position, look at every reachable station within the next 500-mile tank range and pick the cheapest one. Repeat until the destination is within range.

### Caching

Two in-process caches (plain dicts, no Redis needed at this scope):

- **Geocode cache** — keyed on the normalised location string. Means a route like `Austin, TX → Dallas, TX` followed by `Dallas, TX → Chicago, IL` only geocodes Dallas once.
- **Spatial index cache** — keyed on an MD5 hash of the decoded route point sequence, capped at 100 entries. Rebuilding the KD-tree is the most expensive local step; a repeat request for the same route skips it entirely.

---

## Setup & how to use it

### Environment & install

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

> **Note on Django version:** This project uses **Django 4.2 LTS** (the latest release compatible with Python 3.9). Django 5.x requires Python ≥ 3.10 and Django 6.x requires Python ≥ 3.12. If you're running Python 3.12+, you can upgrade `requirements.txt` to `Django==6.0.7` and it will work without any other changes.

Optional environment variables (all have safe local defaults):

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | insecure dev key | Secret key — always override in production |
| `DJANGO_DEBUG` | `True` | Set to `False` in production |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated allowed hosts |

### Migrate & load data

```bash
python manage.py migrate
python manage.py load_fuel_data
```

The load command prints a summary: how many stations were inserted and how many were skipped because their city wasn't in the reference dataset.

### Run the server

```bash
python manage.py runserver
```

### Using it in Postman

- **Method:** `POST`
- **URL:** `http://localhost:8000/api/route/`
- **Headers:** `Content-Type: application/json`
- **Body (raw JSON):**
```json
{
    "start": "Austin, TX",
    "finish": "Chicago, IL"
}
```

**Example response:**
```json
{
    "route_geometry": "<encoded polyline string>",
    "stops": [
        {
            "name": "PWI #168",
            "city": "Georgetown",
            "state": "TX",
            "address": "I-35, EXIT 266 & SR-195",
            "price": 2.799,
            "lat": 30.633038,
            "lon": -97.670704
        }
    ],
    "total_fuel_cost": 337.68,
    "total_distance_miles": 1160.6
}
```

### Response fields explained

- **`route_geometry`** — the full driving route as a [Google encoded polyline](https://developers.google.com/maps/documentation/utilities/polylineencoding). You can paste it directly into [geojson.io](https://geojson.io) or render it with Leaflet/Mapbox. This is the "map of the route" the spec asks for.
- **`stops`** — ordered list of recommended fuel stops. Each stop has the station name, location, price per gallon, and coordinates.
- **`total_fuel_cost`** — total USD spent on fuel across the whole trip, assuming **10 MPG** and a **500-mile max tank range**.
- **`total_distance_miles`** — driving distance in miles (from OSRM).

### Tips

- Always use **"City, State"** format (e.g. `"Dallas, TX"`, `"Denver, CO"`). Full state names also work but abbreviations are most reliable.
- Sending the same request twice will be noticeably faster the second time — both the geocoder and the spatial index are cached in-process.
- Bad inputs return a clean **400** with an `"error"` field explaining the problem. You'll never get a 500 from a bad location string.

---

## Running the tests

```bash
pytest api/tests/ -v
```

Tests cover: a normal multi-stop trip, a short trip that needs no stops, a route with no eligible stations (should return empty gracefully), and a window with multiple candidates to confirm the cheapest is always selected.

