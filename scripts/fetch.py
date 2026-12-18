"""Pull Fishtown (ZIP 19125) records from Philadelphia's public Carto SQL API.

Writes one JSON file per dataset into data/raw/. No API key needed.
Usage: python scripts/fetch.py
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

API = "https://phl.carto.com/api/v2/sql"
ZIP = "19125"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")

FOOD_TYPES = (
    "'Food Preparing and Serving'",
    "'Food Preparing and Serving (30+ SEATS)'",
    "'Food Establishment, Retail Permanent Location'",
    "'Food Establishment, Retail Perm Location (Large)'",
    "'Food Caterer'",
    "'Sidewalk Cafe'",
)

QUERIES = {
    "properties": f"""
        SELECT parcel_number, location, unit, owner_1, owner_2, market_value,
               sale_date, sale_price, year_built, category_code_description,
               building_code_description_new, total_livable_area,
               number_of_bedrooms, number_of_bathrooms, number_stories, zoning,
               ST_Y(the_geom) AS lat, ST_X(the_geom) AS lon
        FROM opa_properties_public
        WHERE zip_code LIKE '{ZIP}%'
    """,
    "assessments": f"""
        SELECT a.parcel_number, a.year, a.market_value
        FROM assessments a
        JOIN opa_properties_public p ON p.parcel_number = a.parcel_number
        WHERE p.zip_code LIKE '{ZIP}%'
    """,
    "violations": f"""
        SELECT opa_account_num, address, casenumber, violationdate,
               violationcodetitle, violationstatus, simplifiedviolationstatus,
               casestatus, caseprioritydesc
        FROM violations
        WHERE zip LIKE '{ZIP}%'
    """,
    "permits": f"""
        SELECT opa_account_num, address, permitnumber, permittype,
               permitdescription, typeofwork, approvedscopeofwork,
               permitissuedate, status, contractorname
        FROM permits
        WHERE zip LIKE '{ZIP}%'
    """,
    "requests_311": f"""
        SELECT service_request_id, status, service_name, requested_datetime,
               closed_datetime, address, lat, lon
        FROM public_cases_fc
        WHERE zipcode LIKE '{ZIP}%'
          AND requested_datetime >= now() - interval '3 years'
    """,
    # Deeds from the Department of Records. Buyer and seller names
    # (grantors/grantees) are deliberately not fetched.
    "transfers": f"""
        SELECT opa_account_num, document_id, document_type, display_date,
               recording_date, total_consideration, property_count,
               street_address, unit_num
        FROM rtt_summary
        WHERE zip_code LIKE '{ZIP}%'
          AND document_type ILIKE '%DEED%'
          AND display_date >= '1970-01-01'
    """,
    "licenses": f"""
        SELECT opa_account_num, address, licensenum, licensetype,
               rentalcategory, numberofunits, business_name, legalentitytype,
               initialissuedate, mostrecentissuedate, expirationdate,
               inactivedate, licensestatus,
               ST_Y(the_geom) AS lat, ST_X(the_geom) AS lon
        FROM business_licenses
        WHERE zip LIKE '{ZIP}%'
          AND (licensetype IN ({", ".join(FOOD_TYPES)}) OR licensetype = 'Rental')
    """,
}


def run(sql):
    body = urllib.parse.urlencode({"q": " ".join(sql.split())}).encode()
    req = urllib.request.Request(API, data=body, headers={"User-Agent": "fishtown-data/0.1"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                payload = json.load(r)
            if "error" in payload:
                raise RuntimeError(payload["error"])
            return payload["rows"]
        except Exception as e:  # network hiccups: retry with backoff
            if attempt == 3:
                raise
            print(f"  retry after error: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))


def main():
    os.makedirs(RAW, exist_ok=True)
    for name, sql in QUERIES.items():
        t = time.time()
        rows = run(sql)
        with open(os.path.join(RAW, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(rows, f)
        print(f"{name}: {len(rows):,} rows ({time.time() - t:.1f}s)")
    with open(os.path.join(RAW, "fetched_at.txt"), "w") as f:
        f.write(time.strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
