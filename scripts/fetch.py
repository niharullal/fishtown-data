"""Pull records and nearby places for Fishtown, Northern Liberties and East Kensington.

Coverage is defined by the neighborhood boundaries in data/boundaries.json, not by
ZIP code (Fishtown and Northern Liberties both straddle ZIP lines). Each dataset is
queried by bounding box, then trimmed to the boundaries with a point-in-polygon test.

Writes one JSON file per dataset into data/raw/. No API keys needed.
Usage: python scripts/fetch.py
"""
import csv
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
UA = {"User-Agent": "fishtown-data/0.2 (+https://github.com/niharullal/fishtown-data)"}
CARTO = "https://phl.carto.com/api/v2/sql"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
SCHOOLS = "https://services.arcgis.com/fLeGjb7u4uXqeF9q/arcgis/rest/services/Schools/FeatureServer/0/query"
CHILDCARE = "https://data.pa.gov/resource/ajn5-kaxt.json"
GTFS = "https://www3.septa.org/developer/gtfs_public.zip"

with open(os.path.join(ROOT, "data", "boundaries.json"), encoding="utf-8") as f:
    HOODS = json.load(f)["neighborhoods"]
for h in HOODS:
    pts = [pt for poly in h["polygons"] for ring in poly for pt in ring]
    h["box"] = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))

# Records: the boundaries' envelope. Places: about a mile beyond it, since the
# nearest grocery store or station can sit outside the neighborhood.
W = min(h["box"][0] for h in HOODS) - 0.001
S = min(h["box"][1] for h in HOODS) - 0.001
E = max(h["box"][2] for h in HOODS) + 0.001
N = max(h["box"][3] for h in HOODS) + 0.001
PW, PS, PE, PN = W - 0.019, S - 0.015, E + 0.019, N + 0.015
ENV = f"ST_MakeEnvelope({W},{S},{E},{N},4326)"
PENV = f"ST_MakeEnvelope({PW},{PS},{PE},{PN},4326)"


def in_ring(x, y, ring):
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def hood_of(lat, lon):
    """Neighborhood name containing the point, or None."""
    try:
        x, y = float(lon), float(lat)
    except (TypeError, ValueError):
        return None
    for h in HOODS:
        b = h["box"]
        if not (b[0] <= x <= b[2] and b[1] <= y <= b[3]):
            continue
        for poly in h["polygons"]:
            if in_ring(x, y, poly[0]) and not any(in_ring(x, y, hole) for hole in poly[1:]):
                return h["name"]
    return None


def get(url, data=None, timeout=300, tries=4):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # network hiccups: retry with backoff
            if attempt == tries - 1:
                raise
            print(f"  retry after error: {e}", file=sys.stderr)
            time.sleep(10 * (attempt + 1))


def carto(sql):
    body = urllib.parse.urlencode({"q": " ".join(sql.split())}).encode()
    payload = json.loads(get(CARTO, body))
    if "error" in payload:
        raise RuntimeError(payload["error"])
    return payload["rows"]


FOOD_TYPES = (
    "'Food Preparing and Serving'",
    "'Food Preparing and Serving (30+ SEATS)'",
    "'Food Establishment, Retail Permanent Location'",
    "'Food Establishment, Retail Perm Location (Large)'",
    "'Food Caterer'",
    "'Sidewalk Cafe'",
)
GEO = "ST_Y(the_geom) AS lat, ST_X(the_geom) AS lon"

RECORDS = {
    "properties": f"""
        SELECT parcel_number, location, unit, zip_code, owner_1, market_value,
               sale_date, sale_price, year_built, category_code_description,
               building_code_description_new, total_livable_area,
               number_of_bedrooms, number_of_bathrooms, number_stories, zoning, {GEO}
        FROM opa_properties_public WHERE the_geom && {ENV}
    """,
    "assessments": f"""
        SELECT a.parcel_number, a.year, a.market_value
        FROM assessments a JOIN opa_properties_public p ON p.parcel_number = a.parcel_number
        WHERE p.the_geom && {ENV}
    """,
    "violations": f"""
        SELECT opa_account_num, address, casenumber, violationdate, violationcodetitle,
               violationstatus, simplifiedviolationstatus, casestatus, caseprioritydesc, {GEO}
        FROM violations WHERE the_geom && {ENV}
    """,
    "permits": f"""
        SELECT opa_account_num, address, permitnumber, permittype, permitdescription,
               typeofwork, approvedscopeofwork, permitissuedate, status, {GEO}
        FROM permits WHERE the_geom && {ENV}
    """,
    "requests_311": f"""
        SELECT service_request_id, status, service_name, requested_datetime,
               closed_datetime, address, lat, lon
        FROM public_cases_fc
        WHERE the_geom && {ENV} AND requested_datetime >= now() - interval '3 years'
    """,
    # Deeds from the Department of Records. Buyer and seller names
    # (grantors/grantees) are deliberately not fetched.
    "transfers": f"""
        SELECT opa_account_num, document_id, document_type, display_date, recording_date,
               total_consideration, property_count, street_address, unit_num, {GEO}
        FROM rtt_summary
        WHERE the_geom && {ENV} AND document_type ILIKE '%DEED%' AND display_date >= '1970-01-01'
    """,
    "licenses": f"""
        SELECT opa_account_num, address, zip, licensenum, licensetype, rentalcategory,
               numberofunits, business_name, legalentitytype, initialissuedate,
               mostrecentissuedate, expirationdate, inactivedate, licensestatus, {GEO}
        FROM business_licenses
        WHERE the_geom && {ENV}
          AND (licensetype IN ({", ".join(FOOD_TYPES)}) OR licensetype = 'Rental')
    """,
}


def fetch_records():
    out = {}
    for name, sql in RECORDS.items():
        t = time.time()
        out[name] = carto(sql)
        print(f"{name}: {len(out[name]):,} rows in box ({time.time() - t:.1f}s)")
    parcel_hood = {}
    for p in out["properties"]:
        p["hood"] = hood_of(p["lat"], p["lon"])
        if p["hood"]:
            parcel_hood[p["parcel_number"]] = p["hood"]
    out["properties"] = [p for p in out["properties"] if p["hood"]]
    out["assessments"] = [a for a in out["assessments"] if a["parcel_number"] in parcel_hood]
    for name in ("violations", "permits", "transfers", "licenses", "requests_311"):
        kept = []
        for r in out[name]:
            r["hood"] = parcel_hood.get(r.get("opa_account_num")) or hood_of(r.get("lat"), r.get("lon"))
            if r["hood"]:
                kept.append(r)
        out[name] = kept
    for name, rows in out.items():
        print(f"  {name}: {len(rows):,} inside the neighborhoods")
    return out


# ---------- nearby places ----------

def title(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    if s.isupper() or s.islower():
        s = re.sub(r"[A-Za-z]+('[A-Za-z]+)?", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), s)
        s = re.sub(r"\b(Llc|Inc|Ii|Iii|Pa|Ymca|Kipp|Stem|Bvm|Ywca)\b", lambda m: m.group(0).upper(), s)
        s = re.sub(r"\b(Mc)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    return s


def place(cat, kind, name, lat, lon, detail="", poly=None):
    p = {"c": cat, "k": kind, "n": name, "y": round(float(lat), 5), "x": round(float(lon), 5)}
    if detail:
        p["d"] = detail
    if poly:
        p["p"] = poly
    return p


def overpass():
    bb = f"({PS},{PW},{PN},{PE})"
    q = f"""[out:json][timeout:180];
area["wikidata"="Q1345"]->.phl;
(
 nwr["shop"~"^(supermarket|grocery|greengrocer)$"]{bb}(area.phl);
 nwr["amenity"="pharmacy"]{bb}(area.phl);
 nwr["leisure"="fitness_centre"]{bb}(area.phl);
 nwr["leisure"="sports_centre"]["sport"~"fitness|yoga|climbing|crossfit|boxing|pilates|martial_arts"]{bb}(area.phl);
);
out center tags;
way["leisure"="park"]["name"]{bb}(area.phl);
out geom tags;"""
    body = urllib.parse.urlencode({"data": q}).encode()
    last = None
    for attempt in range(6):
        url = OVERPASS[attempt % len(OVERPASS)]
        try:
            raw = get(url, body, timeout=240, tries=1)
            return json.loads(raw)["elements"]
        except Exception as e:  # Overpass mirrors are often busy: rotate and back off
            last = e
            print(f"  overpass retry ({url}): {e}", file=sys.stderr)
            time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"Overpass unavailable: {last}")


GROCERY_KIND = {"supermarket": "Supermarket", "grocery": "Grocery store", "greengrocer": "Produce market"}


def osm_places(elements):
    places, osm_parks = [], []
    for e in elements:
        t = e.get("tags", {})
        name = t.get("name")
        if not name:
            continue
        if t.get("leisure") == "park":
            if e.get("geometry"):
                osm_parks.append((name, [[[[round(g["lon"], 5), round(g["lat"], 5)] for g in e["geometry"]]]]))
            continue
        lat = e.get("lat") or e.get("center", {}).get("lat")
        lon = e.get("lon") or e.get("center", {}).get("lon")
        if lat is None:
            continue
        if t.get("shop") in GROCERY_KIND:
            places.append(place("grocery", GROCERY_KIND[t["shop"]], name, lat, lon))
        elif t.get("amenity") == "pharmacy":
            places.append(place("pharmacy", "Pharmacy", name, lat, lon))
        else:
            sport = t.get("sport", "").replace("_", " ").split(";")[0]
            kind = "Gym" if t.get("leisure") == "fitness_centre" else (sport.title() + " studio" if sport else "Gym")
            places.append(place("gym", kind, name, lat, lon))
    return places, osm_parks


def parks(osm_parks):
    rows = carto(f"""
        SELECT park_name, ppr_use, acreage,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(the_geom, 0.00004), 5) AS g
        FROM ppr_properties
        WHERE the_geom && {PENV}
          AND property_classification IN ('PARK', 'MANAGED_SITE', 'PATHWAY')
          AND ppr_use <> 'HISTORIC_SITE'
    """)
    merged = {}
    for r in rows:
        g = json.loads(r["g"])
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        m = merged.setdefault(r["park_name"], {"polys": [], "acres": 0, "use": r["ppr_use"]})
        m["polys"] += polys
        m["acres"] += r["acreage"] or 0
    out = []
    for name, m in merged.items():
        pts = [pt for poly in m["polys"] for pt in poly[0]]
        cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        use = {"RECREATION_SITE": "Recreation center", "SPORTS_COMPLEX": "Fields", "GREENWAY": "Greenway",
               "SQUARE_PLAZA": "Park"}.get(m["use"], "Park")
        out.append(place("park", use, name, cy, cx, f"{m['acres']:.1f} acres", m["polys"]))
    # Add OpenStreetMap parks the city doesn't run (Liberty Lands, for example).
    # Skip OSM copies of city parks: same name, or centered within ~150 m of one.
    known = {re.sub(r"[^a-z]", "", n.lower()) for n in merged}
    for name, poly in osm_parks:
        key = re.sub(r"[^a-z]", "", name.lower())
        pts = poly[0][0]
        cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        near = any(abs(o["y"] - cy) < 0.00135 and abs(o["x"] - cx) < 0.00175 for o in out)
        if near or key in known or re.search(r"historic site|house$", name, re.I):
            continue
        known.add(key)
        out.append(place("park", "Park", name, cy, cx, "", poly))
    return out


SCHOOL_TYPE = {"DISTRICT": "Public", "CHARTER": "Charter", "ARCHDIOCESE": "Catholic", "PRIVATE": "Private"}


def schools():
    params = urllib.parse.urlencode({
        "where": "1=1", "outFields": "school_name_label,grade_org,type_specific,street_address",
        "geometry": f"{PW},{PS},{PE},{PN}", "geometryType": "esriGeometryEnvelope", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects", "outSR": 4326, "f": "json",
    })
    data = json.loads(get(f"{SCHOOLS}?{params}"))
    out = []
    for f in data["features"]:
        a = f["attributes"]
        kind = SCHOOL_TYPE.get((a["type_specific"] or "").upper(), title(a["type_specific"] or "School"))
        grades = (a["grade_org"] or "").replace("PREK", "Pre-K")
        out.append(place("school", kind + " school", title(a["school_name_label"]), f["geometry"]["y"], f["geometry"]["x"],
                         f"Grades {grades}" if grades else ""))
    return out


def daycares():
    # Licensed child care centers only. Family and group child care homes are run
    # out of private residences, so they are left out.
    params = urllib.parse.urlencode({
        "$where": f"within_box(geocoded_column, {PN}, {PW}, {PS}, {PE}) AND provider_type = 'Child Care Center' "
                  "AND capacity != 'School Age Provider' AND facility_county = 'Philadelphia'",
        "$select": "facility_name,facility_address,star_level,capacity,geocoded_column",
        "$limit": 5000,
    })
    rows = json.loads(get(f"{CHILDCARE}?{params}"))
    out = []
    for r in rows:
        g = r.get("geocoded_column")
        if not g:
            continue
        bits = [r["star_level"].replace("STAR", "Keystone STAR") if r.get("star_level", "").startswith("STAR") else ""]
        if (r.get("capacity") or "").isdigit():
            bits.append(f"{r['capacity']} children")
        out.append(place("daycare", "Child care center", title(r["facility_name"]), g["coordinates"][1], g["coordinates"][0],
                         ", ".join(b for b in bits if b)))
    return out


def transit():
    """Stops from SEPTA's GTFS feed (Trip Planning Data, used under SEPTA's license agreement)."""
    outer = zipfile.ZipFile(io.BytesIO(get(GTFS, timeout=600)))
    out = []
    for feed in ("google_bus.zip", "google_rail.zip"):
        z = zipfile.ZipFile(io.BytesIO(outer.read(feed)))

        def rows(name):
            return csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig"))

        routes = {r["route_id"]: r for r in rows("routes.txt")}
        stops = {s["stop_id"]: s for s in rows("stops.txt")
                 if s["stop_lat"] and PS <= float(s["stop_lat"]) <= PN and PW <= float(s["stop_lon"]) <= PE}
        serving = {}
        for rs in rows("route_stops.txt"):
            if rs["stop_id"] in stops and not rs["route_id"].endswith("_OWL"):
                serving.setdefault(rs["stop_id"], set()).add(rs["route_id"])
        for sid, rids in serving.items():
            s = stops[sid]
            for rid in rids:
                r = routes[rid]
                rt, short = r["route_type"], r["route_short_name"] or rid
                if feed == "google_rail.zip":
                    kind, label = "Regional Rail", r["route_long_name"]
                elif rt == "1":
                    kind, label = ("El" if short.startswith("L") else "Subway"), short
                elif rt == "0":
                    kind, label = "Trolley", short
                else:
                    kind, label = "Bus", short
                out.append((kind, s["stop_name"], float(s["stop_lat"]), float(s["stop_lon"]), label))
    # One place per stop name and mode; both directions of a street stop share a name.
    merged = {}
    for kind, name, lat, lon, label in out:
        key = (kind, re.sub(r"\s*-\s*(FS|NS|MBFS|MBNS|FSL|NSL)$", "", name.strip()))
        m = merged.setdefault(key, {"lat": lat, "lon": lon, "routes": set()})
        m["routes"].add(label)
    places = []
    for (kind, name), m in merged.items():
        rl = sorted(m["routes"], key=lambda s: (len(s), s))
        places.append(place("transit", kind, name, m["lat"], m["lon"], ", ".join(rl)))
    return places


def main():
    os.makedirs(RAW, exist_ok=True)
    for name, rows in fetch_records().items():
        with open(os.path.join(RAW, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(rows, f)

    t = time.time()
    shops, osm_parks = osm_places(overpass())
    places = shops + parks(osm_parks) + schools() + daycares() + transit()
    counts = {}
    for p in places:
        counts[p["c"]] = counts.get(p["c"], 0) + 1
    print(f"places: {counts} ({time.time() - t:.1f}s)")
    with open(os.path.join(RAW, "places.json"), "w", encoding="utf-8") as f:
        json.dump(places, f, separators=(",", ":"))
    with open(os.path.join(RAW, "fetched_at.txt"), "w") as f:
        f.write(time.strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
