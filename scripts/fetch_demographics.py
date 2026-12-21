"""Fetch American Community Survey 5-year estimates for the census tracts around the
coverage area, plus Philadelphia as a whole, into data/demographics.json.

ACS data changes once a year, so this runs by hand, not in the weekly refresh:
    python scripts/fetch_demographics.py            # newest year available
    python scripts/fetch_demographics.py 2024       # a specific year

It reads the Census Bureau's table-based summary files, which need no API key.
Each file covers every geography in the country, so it is streamed and only the
Philadelphia rows are kept. Race and ethnicity are left out on purpose; see README.
"""
import io
import json
import os
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch import HOODS, W, S, E, N, UA, hood_of  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "demographics.json")
SF = "https://www2.census.gov/programs-surveys/acs/summary_file/{y}/table-based-SF/data/5YRData/acsdt5y{y}-{t}.dat"
TRACTS = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer/10/query"
COUNTY = "0500000US42101"
TRACT_PREFIX = "1400000US42101"

# key: (table, cell, keep the margin of error too)
FIELDS = {
    "pop": ("b01003", "E001", False),
    "age": ("b01002", "E001", False),
    "income": ("b19013", "E001", True),
    "rent": ("b25064", "E001", True),
    "value": ("b25077", "E001", True),
    "hh_tenure": ("b25003", "E001", False),
    "renters": ("b25003", "E003", False),
    "hh": ("b11005", "E001", False),
    "kids": ("b11005", "E002", False),
    "hh_type": ("b11001", "E001", False),
    "alone": ("b11001", "E008", False),
    "edu_base": ("b15003", "E001", False),
    "ba": ("b15003", "E022", False),
    "ma": ("b15003", "E023", False),
    "prof": ("b15003", "E024", False),
    "phd": ("b15003", "E025", False),
    "workers": ("b08301", "E001", False),
    "drove": ("b08301", "E003", False),
    "transit": ("b08301", "E010", False),
    "bike": ("b08301", "E018", False),
    "walked": ("b08301", "E019", False),
    "wfh": ("b08301", "E021", False),
    "hh_veh": ("b08201", "E001", False),
    "no_car": ("b08201", "E002", False),
}


def open_url(url, timeout=600):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)


def year_available(y):
    try:
        with open_url(SF.format(y=y, t="b01003"), timeout=60) as r:
            return r.status == 200
    except Exception:
        return False


def tracts():
    q = urllib.parse.urlencode({
        "geometry": f"{W},{S},{E},{N}", "geometryType": "esriGeometryEnvelope", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects", "outFields": "GEOID,BASENAME,CENTLAT,CENTLON",
        "returnGeometry": "true", "outSR": 4326, "geometryPrecision": 5, "f": "geojson",
    })
    with open_url(TRACTS + "?" + q, timeout=180) as r:
        feats = json.load(r)["features"]
    out = []
    for f in feats:
        p, g = f["properties"], f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        lat, lon = float(p["CENTLAT"]), float(p["CENTLON"])
        out.append({"geoid": p["GEOID"], "name": "Census Tract " + p["BASENAME"],
                    "hood": hood_of(lat, lon), "poly": polys})
    return out


def num(s):
    # The summary files mark suppressed or unavailable values with negative codes.
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    if v < 0:
        return None
    return int(v) if v.is_integer() else v


def read_table(y, table, wanted):
    rows = {}
    with open_url(SF.format(y=y, t=table)) as r:
        lines = io.TextIOWrapper(r, encoding="utf-8", errors="replace")
        header = next(lines).rstrip("\n").split("|")
        col = {h: i for i, h in enumerate(header)}
        for line in lines:
            geo = line[:line.find("|")]
            if geo != COUNTY and not (geo.startswith(TRACT_PREFIX) and geo[9:] in wanted):
                continue
            rows[geo] = (line.rstrip("\n").split("|"), col)
    return table.upper(), rows


def main():
    years = [int(sys.argv[1])] if len(sys.argv) > 1 else [y for y in (2026, 2025, 2024, 2023)]
    year = next((y for y in years if year_available(y)), None)
    if not year:
        sys.exit("No ACS 5-year summary files found for " + ", ".join(map(str, years)))
    ts = tracts()
    wanted = {t["geoid"] for t in ts}
    print(f"ACS {year - 4}-{year}: {len(ts)} tracts")

    stats = {COUNTY: {}}
    stats.update({TRACT_PREFIX[:9] + g: {} for g in wanted})
    for table in sorted({f[0] for f in FIELDS.values()}):
        up, rows = read_table(year, table, wanted)
        print(f"  {up}: {len(rows)} rows")
        for key, (t, cell, moe) in FIELDS.items():
            if t != table:
                continue
            for geo, (vals, col) in rows.items():
                if geo not in stats:
                    continue
                stats[geo][key] = num(vals[col[f"{up}_{cell}"]])
                if moe:
                    stats[geo][key + "_moe"] = num(vals[col[f"{up}_M{cell[1:]}"]])

    for t in ts:
        t["s"] = stats["1400000US" + t["geoid"]]
    data = {
        "source": f"U.S. Census Bureau, American Community Survey {year - 4}-{year} 5-year estimates; tract shapes from TIGERweb (2020 tracts)",
        "years": f"{year - 4}-{year}",
        "city": stats[COUNTY],
        "hoods": [h["name"] for h in HOODS],
        "tracts": ts,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"Wrote {OUT} ({os.path.getsize(OUT) // 1024} KB)")


if __name__ == "__main__":
    main()
