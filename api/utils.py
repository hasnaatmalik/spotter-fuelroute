"""
Core algorithm for the Fuel Route Optimizer.

Five logical sections:
  1. In-process caches (geocode + spatial-index)
  2. geocode()  — Nominatim with cache
  3. get_osrm_route()  — single OSRM call
  4. build_spatial_index()  — KD-tree over route points, cached by route hash
  5. find_optimal_stops()  — greedy cheapest-stop selection
  6. get_route_data()  — top-level orchestrator
"""
import hashlib
import math
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

import numpy as np
import polyline as polyline_lib
import requests
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderUnavailable
from scipy.spatial import cKDTree

from .models import FuelStation

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MAX_RANGE_MILES = 500
MPG = 10
MILES_PER_METER = 0.000621371
METERS_PER_DEGREE_LAT = 111_320  # approximate
ROUTE_BUFFER_DEGREES = 0.5        # bounding-box padding
MAX_NEAR_MILES = 5                # station must be within 5 miles of route
SPATIAL_CACHE_MAX = 100
MILES_TO_METERS = 1609.344

_geolocator = Nominatim(user_agent="spotter-fuelroute/1.0")

# ---------------------------------------------------------------------------
# 1. Caches
# ---------------------------------------------------------------------------

# Geocode cache: normalised location string → (lat, lon)
_geocode_cache: Dict[str, Tuple[float, float]] = {}

# Spatial-index cache: MD5(route_points) → (cKDTree, ref_lat)
# Uses OrderedDict so we can evict the oldest entry when the cap is hit.
_spatial_cache: OrderedDict = OrderedDict()


def _route_cache_key(route_points: List[Tuple[float, float]]) -> str:
    """MD5 hash of the decoded route point sequence."""
    raw = str(route_points).encode("utf-8")
    return hashlib.md5(raw).hexdigest()


# ---------------------------------------------------------------------------
# 2. Geocoding
# ---------------------------------------------------------------------------

def geocode(location: str) -> Tuple[float, float]:
    """
    Return (lat, lon) for a location string like 'Austin, TX'.

    Checks the in-process cache first.  On a Nominatim miss, timeout, or
    network error raises ValueError with a human-readable message — callers
    should surface this as a 400.
    """
    cache_key = location.strip().upper()
    if cache_key in _geocode_cache:
        return _geocode_cache[cache_key]

    try:
        result = _geolocator.geocode(location, timeout=10, country_codes="us")
    except (GeocoderTimedOut, GeocoderUnavailable) as exc:
        raise ValueError(
            f"Geocoding service timed out or is unavailable for '{location}'. "
            "Please try again shortly."
        ) from exc

    if result is None:
        raise ValueError(
            f"Could not geocode '{location}'. "
            "Make sure it's a real US city in 'City, State' format."
        )

    coords = (result.latitude, result.longitude)
    _geocode_cache[cache_key] = coords
    return coords


# ---------------------------------------------------------------------------
# 3. OSRM routing
# ---------------------------------------------------------------------------

def get_osrm_route(
    start_coords: Tuple[float, float],
    end_coords: Tuple[float, float],
) -> Tuple[str, float]:
    """
    Call OSRM's public demo server and return (encoded_polyline, distance_meters).

    This is intentionally a single HTTP call — the polyline encodes the full
    route geometry and the distance comes back in the same response.
    """
    s_lat, s_lon = start_coords
    e_lat, e_lon = end_coords

    url = (
        f"http://router.project-osrm.org/route/v1/driving/"
        f"{s_lon},{s_lat};{e_lon},{e_lat}"
        f"?overview=full&geometries=polyline"
    )

    try:
        response = requests.get(url, timeout=15)
        response.raise_for_status()
    except requests.exceptions.Timeout:
        raise ValueError("Routing service timed out. Please try again.")
    except requests.exceptions.RequestException as exc:
        raise ValueError(f"Routing service error: {exc}") from exc

    data = response.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("No route found between those locations.")

    route = data["routes"][0]
    encoded_polyline = route["geometry"]
    distance_meters = route["distance"]
    return encoded_polyline, distance_meters


# ---------------------------------------------------------------------------
# 4. Spatial filtering — KD-tree with caching
# ---------------------------------------------------------------------------

def _lat_lon_to_meters(lat: float, lon: float, ref_lat: float) -> Tuple[float, float]:
    """Project (lat, lon) to approximate planar (x, y) in metres."""
    x = lon * METERS_PER_DEGREE_LAT * math.cos(math.radians(ref_lat))
    y = lat * METERS_PER_DEGREE_LAT
    return x, y


def build_spatial_index(
    route_points: List[Tuple[float, float]],
) -> Tuple[List[Dict], cKDTree, float]:
    """
    Given decoded route points, return stations within MAX_NEAR_MILES of the route.

    Uses an MD5-keyed in-process cache so repeat requests for the same route
    skip rebuilding the KD-tree.

    Returns:
        eligible_stations: list of dicts with station data + route_offset_miles
        tree:              cKDTree over route points (metres)
        ref_lat:           reference latitude used for projection
    """
    cache_key = _route_cache_key(route_points)

    if cache_key in _spatial_cache:
        tree, ref_lat = _spatial_cache[cache_key]
        # Re-fetch eligible stations (cheap DB query) using same tree
        eligible = _query_stations(tree, ref_lat, route_points)
        # Move to end (most-recently-used)
        _spatial_cache.move_to_end(cache_key)
        return eligible, tree, ref_lat

    # Bounding-box prefilter
    lats = [p[0] for p in route_points]
    lons = [p[1] for p in route_points]
    min_lat = min(lats) - ROUTE_BUFFER_DEGREES
    max_lat = max(lats) + ROUTE_BUFFER_DEGREES
    min_lon = min(lons) - ROUTE_BUFFER_DEGREES
    max_lon = max(lons) + ROUTE_BUFFER_DEGREES

    ref_lat = (min_lat + max_lat) / 2

    # Build KD-tree over route points in metres
    route_xy = np.array([_lat_lon_to_meters(lat, lon, ref_lat) for lat, lon in route_points])
    tree = cKDTree(route_xy)

    # Store in cache; evict oldest if over cap
    _spatial_cache[cache_key] = (tree, ref_lat)
    if len(_spatial_cache) > SPATIAL_CACHE_MAX:
        _spatial_cache.popitem(last=False)

    eligible = _query_stations(tree, ref_lat, route_points, min_lat, max_lat, min_lon, max_lon)
    return eligible, tree, ref_lat


def _query_stations(
    tree: cKDTree,
    ref_lat: float,
    route_points: List[Tuple[float, float]],
    min_lat: Optional[float] = None,
    max_lat: Optional[float] = None,
    min_lon: Optional[float] = None,
    max_lon: Optional[float] = None,
) -> List[Dict]:
    """
    Query the DB for stations within the bounding box, then use the KD-tree
    to keep only those within MAX_NEAR_MILES of an actual route point.
    """
    qs = FuelStation.objects.filter(
        latitude__isnull=False,
        longitude__isnull=False,
    )
    if min_lat is not None:
        qs = qs.filter(
            latitude__gte=min_lat,
            latitude__lte=max_lat,
            longitude__gte=min_lon,
            longitude__lte=max_lon,
        )

    max_near_meters = MAX_NEAR_MILES * MILES_TO_METERS
    eligible = []

    for station in qs:
        sx, sy = _lat_lon_to_meters(station.latitude, station.longitude, ref_lat)
        dist_m, nearest_idx = tree.query([sx, sy])
        if dist_m <= max_near_meters:
            # Approximate along-route distance to the nearest route point
            # (used later for greedy stop selection window)
            route_offset_miles = nearest_idx / max(len(route_points) - 1, 1) * _route_length_miles(route_points)
            eligible.append({
                "name": station.name,
                "city": station.city,
                "state": station.state,
                "address": station.address,
                "price": station.retail_price,
                "lat": station.latitude,
                "lon": station.longitude,
                "route_offset_miles": route_offset_miles,
            })

    return eligible


def _route_length_miles(route_points: List[Tuple[float, float]]) -> float:
    """Approximate total route length from the decoded point list."""
    total = 0.0
    for i in range(1, len(route_points)):
        lat1, lon1 = route_points[i - 1]
        lat2, lon2 = route_points[i]
        dlat = (lat2 - lat1) * METERS_PER_DEGREE_LAT
        ref = (lat1 + lat2) / 2
        dlon = (lon2 - lon1) * METERS_PER_DEGREE_LAT * math.cos(math.radians(ref))
        total += math.sqrt(dlat ** 2 + dlon ** 2)
    return total * MILES_PER_METER


# ---------------------------------------------------------------------------
# 5. Greedy cheapest-stop selection
# ---------------------------------------------------------------------------

def find_optimal_stops(
    eligible_stations: List[Dict],
    total_distance_miles: float,
) -> Tuple[List[Dict], float]:
    """
    Walk forward from 0 miles.  At each position, look at every station
    reachable within MAX_RANGE_MILES from the current position.  Pick the
    cheapest one, then advance to it.  Repeat until the destination is
    reachable without another stop.

    Returns:
        stops:          list of stop dicts (name, city, state, address, price, lat, lon)
        total_cost:     total USD spent on fuel
    """
    # Sort by route offset so we always scan forward
    stations = sorted(eligible_stations, key=lambda s: s["route_offset_miles"])

    current_pos = 0.0
    total_cost = 0.0
    stops = []

    while current_pos + MAX_RANGE_MILES < total_distance_miles:
        # All stations reachable from current position within one tank
        candidates = [
            s for s in stations
            if current_pos < s["route_offset_miles"] <= current_pos + MAX_RANGE_MILES
        ]

        if not candidates:
            # No station in range — can't complete the route (graceful exit)
            break

        # Cheapest candidate
        best = min(candidates, key=lambda s: s["price"])

        miles_driven = best["route_offset_miles"] - current_pos
        gallons = miles_driven / MPG
        total_cost += gallons * best["price"]

        stops.append({
            "name": best["name"],
            "city": best["city"],
            "state": best["state"],
            "address": best["address"],
            "price": best["price"],
            "lat": best["lat"],
            "lon": best["lon"],
        })

        current_pos = best["route_offset_miles"]

    # Final leg cost (from last stop to destination)
    remaining_miles = total_distance_miles - current_pos
    if stops:
        last_price = stops[-1]["price"]
    elif stations:
        # No stops made but stations exist — use average price as estimate
        last_price = sum(s["price"] for s in stations) / len(stations)
    else:
        last_price = 0.0

    if remaining_miles > 0 and last_price > 0:
        total_cost += (remaining_miles / MPG) * last_price

    return stops, round(total_cost, 2)


# ---------------------------------------------------------------------------
# 6. Top-level orchestrator
# ---------------------------------------------------------------------------

def get_route_data(start_str: str, finish_str: str) -> dict:
    """
    Orchestrate geocode → route → spatial filter → greedy optimiser.

    Raises ValueError with a user-facing message on any recoverable error.
    """
    start_coords = geocode(start_str)
    finish_coords = geocode(finish_str)

    encoded_polyline, distance_meters = get_osrm_route(start_coords, finish_coords)

    route_points = polyline_lib.decode(encoded_polyline)  # list of (lat, lon)
    total_distance_miles = round(distance_meters * MILES_PER_METER, 2)

    eligible_stations, tree, ref_lat = build_spatial_index(route_points)

    stops, total_fuel_cost = find_optimal_stops(eligible_stations, total_distance_miles)

    return {
        "route_geometry": encoded_polyline,
        "stops": stops,
        "total_fuel_cost": total_fuel_cost,
        "total_distance_miles": total_distance_miles,
    }
