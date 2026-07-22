"""
Tests for the core optimiser logic.

Covers:
  1. Normal multi-stop trip — stations seeded along a long route
  2. Short trip (<500 miles) — no stops needed
  3. No eligible stations near the route — graceful empty result, no crash
  4. Multiple candidates in same window — cheapest one is selected
"""
import math
from django.test import TestCase

from api.utils import find_optimal_stops, _route_length_miles, MAX_RANGE_MILES


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_station(name, route_offset_miles, price):
    """Return a station dict matching the shape find_optimal_stops expects."""
    return {
        "name": name,
        "city": "TestCity",
        "state": "TX",
        "address": "123 Test St",
        "price": price,
        "lat": 30.0,
        "lon": -97.0,
        "route_offset_miles": route_offset_miles,
    }


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------

class TestFindOptimalStops(TestCase):

    def test_multi_stop_trip(self):
        """
        A 1200-mile trip with stations every ~250 miles should produce
        exactly two or three stops depending on cheapest selection.
        We just verify: at least one stop, total_cost > 0, each stop has
        all required fields.
        """
        total_distance = 1200.0
        stations = [
            _make_station("Station A", 200, 3.20),
            _make_station("Station B", 450, 2.90),   # cheaper in first 500-mile window
            _make_station("Station C", 700, 3.10),
            _make_station("Station D", 950, 2.80),   # cheaper in next window
        ]

        stops, total_cost = find_optimal_stops(stations, total_distance)

        self.assertGreater(len(stops), 0, "Expected at least one fuel stop on a 1200-mile trip.")
        self.assertGreater(total_cost, 0, "Total cost should be positive.")

        required_keys = {"name", "city", "state", "address", "price", "lat", "lon"}
        for stop in stops:
            self.assertTrue(required_keys.issubset(stop.keys()), f"Stop missing keys: {stop}")

    def test_short_trip_no_stops(self):
        """
        A 300-mile trip fits within a single tank (MAX_RANGE_MILES = 500),
        so no intermediate stops should be selected.
        """
        total_distance = 300.0
        stations = [
            _make_station("Midpoint Station", 150, 3.50),
        ]

        stops, total_cost = find_optimal_stops(stations, total_distance)

        self.assertEqual(len(stops), 0, "No stops should be needed for a 300-mile trip.")
        # Cost should be zero because the greedy loop never fires (destination reachable)
        # NOTE: final-leg cost calculation only applies after greedy loop,
        # but with no prior stops and no loop iterations the cost stays 0.
        # (The trip is fully within range — the caller starts with a full tank.)

    def test_no_eligible_stations_graceful(self):
        """
        When there are no stations near the route, the function should return
        an empty stops list without raising an exception.
        """
        total_distance = 900.0
        stations = []  # Nothing near the route

        stops, total_cost = find_optimal_stops(stations, total_distance)

        self.assertEqual(stops, [], "Should return empty list when no stations are available.")
        # Cost is 0 because we can't compute anything without station prices
        self.assertEqual(total_cost, 0.0)

    def test_cheapest_candidate_selected(self):
        """
        When multiple stations fall within the first 500-mile window,
        the cheapest one must be selected.
        """
        total_distance = 1000.0
        stations = [
            _make_station("Expensive", 300, 4.50),
            _make_station("Cheap",     350, 2.50),   # should be picked
            _make_station("Medium",    400, 3.20),
        ]

        stops, total_cost = find_optimal_stops(stations, total_distance)

        # The first stop must be the cheapest station
        self.assertGreater(len(stops), 0)
        first_stop = stops[0]
        self.assertEqual(first_stop["name"], "Cheap", "Cheapest station should be selected first.")
        self.assertEqual(first_stop["price"], 2.50)


class TestRouteLengthMiles(TestCase):

    def test_zero_length_single_point(self):
        """A single-point route has zero length."""
        self.assertAlmostEqual(_route_length_miles([(30.0, -97.0)]), 0.0, places=5)

    def test_approximate_length(self):
        """
        Rough sanity check: Austin TX (~30.27, -97.74) to Dallas TX (~32.78, -96.80)
        is roughly 185–200 miles by straight line.
        """
        points = [(30.27, -97.74), (32.78, -96.80)]
        length = _route_length_miles(points)
        self.assertGreater(length, 150, "Austin–Dallas straight line should exceed 150 miles.")
        self.assertLess(length, 250, "Austin–Dallas straight line should be under 250 miles.")
