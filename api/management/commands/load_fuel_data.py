"""
Management command: load_fuel_data

Loads fuel station data from fuel-prices-for-be-assessment.csv into the
FuelStation table, resolving coordinates via a local us_cities.csv lookup
with zero external API calls.

Usage:
    python manage.py load_fuel_data
"""
from pathlib import Path

import pandas as pd
from django.core.management.base import BaseCommand

from api.models import FuelStation

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent


class Command(BaseCommand):
    help = "Load fuel stations from CSV into the database using local city coordinates."

    def handle(self, *args, **options):
        cities_csv = BASE_DIR / "us_cities.csv"
        fuel_csv = BASE_DIR / "fuel-prices-for-be-assessment.csv"

        self.stdout.write("Loading city coordinates from us_cities.csv …")

        # --- Step 1: Build city coordinate lookup dict ---
        # us_cities.csv columns: ID, STATE_CODE, STATE_NAME, CITY, COUNTY, LATITUDE, LONGITUDE
        cities_df = pd.read_csv(cities_csv, usecols=["CITY", "STATE_CODE", "LATITUDE", "LONGITUDE"])
        city_lookup: dict[tuple[str, str], tuple[float, float]] = {}
        for _, row in cities_df.iterrows():
            key = (str(row["CITY"]).strip().upper(), str(row["STATE_CODE"]).strip().upper())
            city_lookup[key] = (float(row["LATITUDE"]), float(row["LONGITUDE"]))

        self.stdout.write(f"  {len(city_lookup):,} cities indexed.")

        # --- Step 2: Load and deduplicate fuel prices CSV ---
        # Columns: OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price
        self.stdout.write("Loading fuel prices from CSV …")
        fuel_df = pd.read_csv(fuel_csv)
        before_dedup = len(fuel_df)
        fuel_df = fuel_df.drop_duplicates(subset=["OPIS Truckstop ID"])
        dupes_dropped = before_dedup - len(fuel_df)
        self.stdout.write(
            f"  {before_dedup:,} rows read, {dupes_dropped:,} duplicate OPIS IDs dropped."
        )

        # --- Step 3: Resolve coordinates and build station objects ---
        loaded = 0
        skipped = 0
        stations = []

        for _, row in fuel_df.iterrows():
            city_key = (
                str(row["City"]).strip().upper(),
                str(row["State"]).strip().upper(),
            )
            coords = city_lookup.get(city_key)
            if coords is None:
                skipped += 1
                continue

            lat, lon = coords
            stations.append(
                FuelStation(
                    opis_id=int(row["OPIS Truckstop ID"]),
                    name=str(row["Truckstop Name"]).strip(),
                    address=str(row["Address"]).strip(),
                    city=str(row["City"]).strip(),
                    state=str(row["State"]).strip(),
                    rack_id=int(row["Rack ID"]),
                    retail_price=float(row["Retail Price"]),
                    latitude=lat,
                    longitude=lon,
                )
            )
            loaded += 1

        # --- Step 4: Clear existing rows and bulk-insert ---
        self.stdout.write("Clearing existing FuelStation records …")
        FuelStation.objects.all().delete()

        self.stdout.write(f"Inserting {loaded:,} stations …")
        FuelStation.objects.bulk_create(stations, ignore_conflicts=True)

        # --- Step 5: Summary ---
        self.stdout.write(
            self.style.SUCCESS(
                f"\nDone.  Loaded: {loaded:,}  |  Skipped (no coords): {skipped:,}"
            )
        )
