# Around the Block

A static site for Fishtown, Northern Liberties and East Kensington in Philadelphia: a "what's nearby" lookup for any address, plus one page per property and per food business, built from public data.

Coverage follows the neighborhood boundaries in `data/boundaries.json` (OpenDataPhilly / Azavea), not ZIP codes, since Fishtown and Northern Liberties straddle ZIP lines. Every dataset is queried by bounding box and trimmed to the boundaries with a point-in-polygon test in `fetch.py`, which also tags each record with its neighborhood.

## How it works

1. `scripts/fetch.py` pulls seven record datasets from the city's public Carto SQL API (`https://phl.carto.com/api/v2/sql`, no key needed) into `data/raw/`:
   - `properties`: Office of Property Assessment parcels
   - `assessments`: assessed value history per parcel
   - `violations`: L&I code violations
   - `permits`: L&I building permits
   - `requests_311`: Philly311 requests, last 3 years
   - `licenses`: food and rental business licenses
   - `transfers`: Department of Records deeds (sale history; buyer and seller names not fetched)

   It also builds `places.json`, the nearby places, from sources reaching about a mile past the boundaries:
   - Grocery stores, pharmacies, gyms: OpenStreetMap via the Overpass API (ODbL, attribution in the footer and map). Limited to Philadelphia city limits so Camden doesn't show up.
   - Transit: SEPTA GTFS (`www3.septa.org/developer/gtfs_public.zip`), stops plus the routes serving them from `route_stops.txt`. SEPTA's license allows redistribution but not commercial use of its trademarks, so no SEPTA logos and no implied endorsement.
   - Parks: Parks and Recreation `ppr_properties` polygons (Carto), plus named OpenStreetMap parks the city doesn't run. Distance to a park is to its nearest edge.
   - Schools: city schools layer (ArcGIS), public, charter, Catholic and private.
   - Daycares: PA Department of Human Services child care provider list (data.pa.gov `ajn5-kaxt`), licensed centers only.
   Demographics are separate, since the American Community Survey (ACS) only updates once a year. `scripts/fetch_demographics.py` writes `data/demographics.json` (committed) from the Census Bureau's table-based summary files, which need no API key (the Census API now requires one). It streams each national table file and keeps Philadelphia's tracts and the city total; tract shapes come from TIGERweb (2020 tracts). Rerun it each December when a new 5-year release lands. Race and ethnicity are left out on purpose, since the site is used to choose where to live.
2. `scripts/build.py` turns them into static HTML in `site/`:
   - `index.html`: "How close is everything?" address lookup with a Leaflet map
   - `records/index.html`: records overview, neighborhood comparison and address search
   - `p/<parcel>.html`: one page per property
   - `r/<license>.html`: one page per food license
   - `restaurants/index.html`: openings, closures, directory
   - `search.json`: address index with coordinates and neighborhood
   - `places.json`, `boundaries.json`: nearby places and outlines for the map
   - `demographics.json`: per-tract figures for the "Who lives around here" card, plus neighborhood and city totals. Neighborhood totals weight each tract by the share of its parcels inside the neighborhood; neighborhood medians are household-weighted averages of tract medians.
   - `restaurants.json`: name and street index for the Restaurants search

   Distances are computed in the browser (`assets/app.js`): straight-line, with walking time estimated as distance x 1.25 at 3 mph.
3. `.github/workflows/refresh.yml` runs both scripts every Monday and deploys `site/` to GitHub Pages. `data/raw/` and `site/` are not committed.

## Run locally

```
python scripts/fetch.py
python scripts/build.py
python -m http.server 8765 -d site
```

Then open http://localhost:8765. Only the Python standard library is used.

## Privacy rules

- Property owners are shown only when the owner is an organization (LLC, Inc, trust, city agency). Individuals are shown as "Private owner".
- Food businesses are shown by trade name. When a license holder looks like a person's name and there is no trade name, the page says "Food business at <address>" instead.
- Rental license holder names are fetched but never displayed. Permit contractor names and deed buyer and seller names are never fetched.
- Family and group child care homes are excluded from daycares because they operate out of private residences.

## Joins and caveats

- Violations, permits and licenses join to properties on `opa_account_num = parcel_number`.
- 311 requests join on normalized street address (about 80% match).
- A food license going inactive can mean a closure or a lapsed renewal.
- Sales come from deed filings (`rtt_summary`), joined on `opa_account_num`. They run a few weeks to two months behind the actual sale, about three weeks fresher than the assessment office's sale fields, which are used as a fallback. Deeds under $1,000 are treated as nominal transfers. A multi-parcel deed's price covers all its parcels and is labeled that way.
- Health inspections are not in the city's open data API; pages link to the city's lookup tool.

## Roadmap

- Assigned public school per address from the School District's catchment boundaries.
- Phase 2: health inspection results, once a permitted source is confirmed.
- Ads, then paid "watch this address" email alerts.
