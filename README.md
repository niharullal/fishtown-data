# Fishtown Records

A static site with one page per property and per food business in Philadelphia ZIP 19125 (Fishtown, East Kensington, part of Port Richmond), built from City of Philadelphia open data.

## How it works

1. `scripts/fetch.py` pulls seven datasets from the city's public Carto SQL API (`https://phl.carto.com/api/v2/sql`, no key needed) into `data/raw/`:
   - `properties`: Office of Property Assessment parcels
   - `assessments`: assessed value history per parcel
   - `violations`: L&I code violations
   - `permits`: L&I building permits
   - `requests_311`: Philly311 requests, last 3 years
   - `licenses`: food and rental business licenses
   - `transfers`: Department of Records deeds (sale history; buyer and seller names not fetched)
2. `scripts/build.py` turns them into static HTML in `site/`:
   - `index.html`: neighborhood overview and address search
   - `p/<parcel>.html`: one page per property
   - `r/<license>.html`: one page per food license
   - `restaurants/index.html`: openings, closures, directory
   - `search.json`: address index for the search box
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
- Permit contractor names and rental license holder names are fetched but never displayed. Deed buyer and seller names are never fetched.

## Joins and caveats

- Violations, permits and licenses join to properties on `opa_account_num = parcel_number`.
- 311 requests join on normalized street address (about 80% match).
- A food license going inactive can mean a closure or a lapsed renewal.
- Sales come from deed filings (`rtt_summary`), joined on `opa_account_num`. They run a few weeks to two months behind the actual sale, about three weeks fresher than the assessment office's sale fields, which are used as a fallback. Deeds under $1,000 are treated as nominal transfers. A multi-parcel deed's price covers all its parcels and is labeled that way.
- Health inspections are not in the city's open data API; pages link to the city's lookup tool.

## Roadmap

- Phase 2: health inspection results, once a permitted source is confirmed.
- Ads, then paid "watch this address" email alerts.
