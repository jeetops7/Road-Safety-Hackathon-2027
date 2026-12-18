"""
DIGIPIN: India Post's open 10-character geocode (4x4 grid, 10 levels, ~4 m cells).

Written from the public algorithm description: bounding box lat 2.5-38.5, lon 63.5-99.5,
each level splits the box into a 4x4 grid labelled with the 16-symbol alphabet below, the
label is appended and the box shrinks to the chosen cell; a '-' is inserted after the 3rd
and 6th symbols. See STATUS.md for how the test vectors were checked.
"""

from __future__ import annotations

from typing import Tuple

GRID = [
    ["F", "C", "9", "8"],
    ["J", "3", "2", "7"],
    ["K", "4", "5", "6"],
    ["L", "M", "P", "T"],
]
MIN_LAT, MAX_LAT, MIN_LON, MAX_LON = 2.5, 38.5, 63.5, 99.5
_LOOKUP = {GRID[r][c]: (r, c) for r in range(4) for c in range(4)}


def encode(lat: float, lon: float, hyphens: bool = False) -> str:
    if not (MIN_LAT <= lat <= MAX_LAT and MIN_LON <= lon <= MAX_LON):
        raise ValueError("coordinates outside the DIGIPIN bounding box (India)")
    min_lat, max_lat, min_lon, max_lon = MIN_LAT, MAX_LAT, MIN_LON, MAX_LON
    out = ""
    for level in range(1, 11):
        lat_div = (max_lat - min_lat) / 4
        lon_div = (max_lon - min_lon) / 4
        row = 3 - int((lat - min_lat) // lat_div)
        col = int((lon - min_lon) // lon_div)
        row = max(0, min(row, 3))
        col = max(0, min(col, 3))
        out += GRID[row][col]
        if hyphens and level in (3, 6):
            out += "-"
        max_lat = min_lat + lat_div * (4 - row)
        min_lat = min_lat + lat_div * (3 - row)
        min_lon = min_lon + lon_div * col
        max_lon = min_lon + lon_div
    return out


def decode(pin: str) -> Tuple[float, float]:
    """Centre of the cell the DIGIPIN names."""
    symbols = pin.replace("-", "").upper()
    if len(symbols) != 10 or any(s not in _LOOKUP for s in symbols):
        raise ValueError("invalid DIGIPIN")
    min_lat, max_lat, min_lon, max_lon = MIN_LAT, MAX_LAT, MIN_LON, MAX_LON
    for s in symbols:
        row, col = _LOOKUP[s]
        lat_div = (max_lat - min_lat) / 4
        lon_div = (max_lon - min_lon) / 4
        max_lat = min_lat + lat_div * (4 - row)
        min_lat = min_lat + lat_div * (3 - row)
        min_lon = min_lon + lon_div * col
        max_lon = min_lon + lon_div
    return (min_lat + max_lat) / 2, (min_lon + max_lon) / 2

