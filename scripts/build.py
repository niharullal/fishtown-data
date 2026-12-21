"""Build the static Fishtown site from data/raw/*.json into site/.

Usage: python scripts/build.py
"""
import collections
import datetime as dt
import html
import json
import os
import re
import hashlib
import shutil
import statistics
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
SITE = os.path.join(ROOT, "site")
SITE_NAME = "Around the Block"


_VERSION = None


def version():
    """Short hash of the assets and data stamp, appended to asset and data URLs
    so browsers drop cached copies as soon as a new build is deployed."""
    global _VERSION
    if _VERSION is None:
        h = hashlib.sha1(str(FETCHED).encode())
        for name in ("app.js", "style.css"):
            with open(os.path.join(ROOT, "assets", name), "rb") as f:
                h.update(f.read())
        _VERSION = h.hexdigest()[:10]
    return _VERSION
AREA = "Fishtown, Northern Liberties and East Kensington"
HOODS = ["Fishtown", "Northern Liberties", "East Kensington"]

FOOD_TYPES = {
    "Food Preparing and Serving",
    "Food Preparing and Serving (30+ SEATS)",
    "Food Establishment, Retail Permanent Location",
    "Food Establishment, Retail Perm Location (Large)",
    "Food Caterer",
}
# Owners matching this are organizations; anything else is treated as a private
# individual and never named on the site.
ENTITY_RE = re.compile(
    r"\b(LLC|L L C|INC|LP|LLP|CORP|CORPORATION|COMPANY|CO|LTD|TRUST|ASSOC|ASSOCIATES|"
    r"ASSOCIATION|PARTNERS|PARTNERSHIP|HOLDINGS|PROPERTIES|REALTY|DEVELOPMENT|"
    r"CITY OF|COMMONWEALTH|AUTHORITY|REDEVELOPMENT|CHURCH|BANK|SCHOOL|UNIVERSITY|"
    r"FOUNDATION|PHILADELPHIA HOUSING)\b"
)


# ---------- helpers ----------

def esc(s):
    return html.escape(str(s if s is not None else ""))


def load(name):
    with open(os.path.join(RAW, f"{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def norm_addr(s):
    return re.sub(r"\s+", " ", (s or "").upper().replace("–", "-")).strip()


def day(s):
    return (s or "")[:10]


def pretty_date(s):
    if not s:
        return ""
    try:
        d = dt.date.fromisoformat(s[:10])
    except ValueError:
        return esc(s)
    return d.strftime("%b %d, %Y").replace(" 0", " ")


def money(v):
    if v in (None, ""):
        return "n/a"
    try:
        return "${:,.0f}".format(float(v))
    except (TypeError, ValueError):
        return "n/a"


KEEP_UPPER = {"LLC", "INC", "LP", "LLP", "II", "III", "IV", "BBQ", "USA", "PA", "ILU", "PK"}


def title_case(s):
    s = clean(s).replace("¿", "'")
    if not s:
        return ""
    if s.isupper() or s.islower():
        s = re.sub(r"[A-Za-z]+('[A-Za-z]+)?",
                   lambda m: m.group(0) if m.group(0).upper() in KEEP_UPPER else m.group(0)[0].upper() + m.group(0)[1:].lower(),
                   s)
        s = re.sub(r"\b(\d+)(St|Nd|Rd|Th)\b", lambda m: m.group(1) + m.group(2).lower(), s)
    return s


LEGAL_SUFFIX = re.compile(r"[,\s]+(LLC|L\.L\.C\.|INC\.?|INCORPORATED|CORP\.?|CORPORATION|CO\.?|LTD\.?|LP|LLP)\s*$", re.I)
INSTITUTION_RE = re.compile(
    r"ACADEMY|SCHOOL|MONTESSORI|CHARTER|CHURCH|SETTLEMENT|PSYCHOTHERAP|DAY ?CARE|CHILD|LEARNING|"
    r"STORAGE|FITNESS|SENIOR|HOSPITAL|NURSING|SCHOLAR|EARLY|HEAD START|SHELTER|MINISTR|TREATMENT|NURS|PHARMACY", re.I)


def strip_legal(name):
    prev = None
    while prev != name:
        prev, name = name, LEGAL_SUFFIX.sub("", name).strip()
    return name


BIZ_WORD_RE = re.compile(
    r"PIZZ|DELI|BAR\b|CAFE|COFFEE|KITCHEN|GRILL|TAVERN|RESTAURANT|BAKE|BREW|MARKET|GROCER|FOOD|PUB\b|"
    r"DINER|TAP\b|HOUSE|CELLAR|DISTILL|DONUT|BURGER|SUSHI|TACO|PASTA|STEAK|WINE|BEER|CREAM|SPIRIT|SALOON|"
    r"LOUNGE|CLUB|SHOP|STORE|SUPPLY|EATS|BBQ|CHICKEN|WINGS|JUICE|TEA\b|THAI|CHINESE|ITALIAN|MEXICAN|"
    r"CATERING|MINI|EXPRESS|PLACE|CORNER|BISTRO|TRATTORIA|CANTINA|OYSTER|BAGEL|SANDWICH|CHEESE|NOODLE|RAMEN|"
    r"\d|&|'S\b", re.I)


def looks_like_person(name):
    """2-3 plain words with no legal suffix and no business word: assume a person's name."""
    if LEGAL_SUFFIX.search(name) or BIZ_WORD_RE.search(name):
        return False
    words = re.findall(r"[A-Za-z.\-]+", name)
    return 2 <= len(words) <= 3


def dba(lic):
    m = re.search(r"\(([^()]+)\)\s*$", lic["business_name"] or "")
    return re.sub(r"^T/?A\s+", "", m.group(1).strip(), flags=re.I) if m else None


def display_name(lic):
    """'Tong Thai LLC (Kalaya)' -> 'Kalaya'. Sole proprietors are never named."""
    name = dba(lic)
    if not name:
        if lic.get("legalentitytype") == "Individual":
            return f"Food business at {title_case(lic['address'])}"
        name = lic["business_name"]
    if re.search(r"\bATTN\b|C/O", name or "", re.I) or (not dba(lic) and looks_like_person(name or "")):
        return f"Food business at {title_case(lic['address'])}"
    return title_case(strip_legal(name)) or f"Food business at {title_case(lic['address'])}"


def is_institution(lic):
    return bool(INSTITUTION_RE.search(lic["business_name"] or ""))


def owner_label(owner):
    if owner and ENTITY_RE.search(owner.upper()):
        return title_case(owner)
    return "Private owner"


def clean(s):
    return re.sub(r"\s+", " ", str(s) if s is not None else "").strip()


def write(path, content):
    full = os.path.join(SITE, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)


LOGO = (
    "<svg class=\"logo\" viewBox=\"0 0 32 32\" aria-hidden=\"true\">"
    "<path d=\"M4 28V14.5L16 5l12 9.5V28z\" fill=\"currentColor\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linejoin=\"round\"/>"
    "<rect x=\"8.5\" y=\"15\" width=\"4.5\" height=\"4.5\" rx=\"1\" fill=\"var(--navy)\"/>"
    "<rect x=\"19\" y=\"15\" width=\"4.5\" height=\"4.5\" rx=\"1\" fill=\"var(--navy)\"/>"
    "<rect x=\"13.5\" y=\"21\" width=\"5\" height=\"7\" rx=\"1\" fill=\"var(--navy)\"/></svg>"
)
SEARCH_ICON = ("<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><circle cx=\"11\" cy=\"11\" r=\"7\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/>"
               "<path d=\"M20 20l-4-4\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linecap=\"round\"/></svg>")

WAVE = (
    "<svg class=\"wave\" viewBox=\"0 0 1440 60\" preserveAspectRatio=\"none\" aria-hidden=\"true\">"
    "<path d=\"M0 30c120 18 240 26 360 18S600 10 720 12s240 30 360 32 240-14 360-22v38H0z\" fill=\"var(--surface-0)\"/></svg>"
)


def hero(eyebrow, title, sub="", extra="", crumb=""):
    c = f"<p class=\"crumb\">{crumb}</p>" if crumb else ""
    e = f"<p class=\"eyebrow\">{esc(eyebrow)}</p>" if eyebrow else ""
    sb = f"<p class=\"hero-sub\">{sub}</p>" if sub else ""
    return f"<div class=\"hero-band\"><div class=\"wrap\">{c}{e}<h1>{esc(title)}</h1>{sb}{extra}</div>{WAVE}</div>"


def badges(items):
    """items: [(kind, text)] where kind in good/warn/bad/neutral."""
    return "<div class=\"badges\">" + "".join(f"<span class=\"badge {k}\">{esc(t)}</span>" for k, t in items if t) + "</div>"


NAV = [("nearby", "index.html", "Nearby"), ("records", "records/index.html", "Records"),
       ("restaurants", "restaurants/index.html", "Restaurants"), ("about", "about.html", "About")]


def page(title, body, depth=0, description="", top="", tab="", head=""):
    up = "../" * depth
    desc = esc(description or f"Public city records for {title}, Philadelphia.")
    nav = "".join(
        f"<a href=\"{up}{href}\"{' class=\"on\" aria-current=\"page\"' if key == tab else ''}>{label}</a>"
        for key, href, label in NAV
    )
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{esc(title)} | {SITE_NAME}</title>"
        f"<meta name=\"description\" content=\"{desc}\">"
        "<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\"><link rel=\"preconnect\" href=\"https://fonts.gstatic.com\" crossorigin>"
        "<link rel=\"stylesheet\" href=\"https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Inter:wght@400;500;600&display=swap\">"
        f"<link rel=\"icon\" href=\"{up}assets/favicon.svg\" type=\"image/svg+xml\">"
        f"<link rel=\"stylesheet\" href=\"{up}assets/style.css?v={version()}\">{head}</head><body>"
        "<header class=\"top\"><div class=\"wrap\">"
        f"<a class=\"brand\" href=\"{up}index.html\">{LOGO}<span>{SITE_NAME}</span></a>"
        f"<nav>{nav}</nav></div></header>"
        f"{top}<main class=\"wrap\">{body}</main>"
        "<footer><div class=\"wrap\">"
        f"<div class=\"foot-brand\">{LOGO}<span>{SITE_NAME}</span></div>"
        f"<p>Covers {AREA}. Built from City of Philadelphia open data, with places from OpenStreetMap, SEPTA and the "
        "Pennsylvania Department of Human Services. Records can lag or contain errors, "
        f"so check the official source before making decisions. Data refreshed {esc(pretty_date(FETCHED))}. "
        "Map data &copy; <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a> contributors.</p>"
        "</div></footer>"
        f"<script src=\"{up}assets/app.js?v={version()}\" data-root=\"{up}\" data-v=\"{version()}\"></script>"
        "</body></html>"
    )


def table(headers, rows, empty="None on record."):
    if not rows:
        return f"<p class=\"muted\">{esc(empty)}</p>"
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<div class=\"tbl\"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def stat(label, value, note="", tone=""):
    n = f"<div class=\"stat-note\">{esc(note)}</div>" if note else ""
    return f"<div class=\"stat {tone}\"><div class=\"stat-label\">{esc(label)}</div><div class=\"stat-value{' small' if len(str(value)) > 13 else ''}\">{esc(value)}</div>{n}</div>"


def sparkline(points, fmt=money):
    """points: [(label, value)] -> single-series SVG line with hover titles + table fallback."""
    pts = [(l, v) for l, v in points if v]
    if len(pts) < 2:
        return ""
    w, h, pad = 600, 220, 30
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    xs = [pad + i * (w - 2 * pad) / (len(pts) - 1) for i in range(len(pts))]
    ys = [h - pad - (v - lo) / span * (h - 2 * pad) for v in vals]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(zip(xs, ys)))
    dots = "".join(
        f"<g class=\"pt\"><circle class=\"hit\" cx=\"{x:.1f}\" cy=\"{y:.1f}\" r=\"12\"/>"
        f"<circle class=\"dot\" cx=\"{x:.1f}\" cy=\"{y:.1f}\" r=\"4\"/>"
        f"<title>{esc(l)}: {esc(fmt(v))}</title></g>"
        for (l, v), x, y in zip(pts, xs, ys)
    )
    first, last = pts[0], pts[-1]
    labels = (
        f"<text x=\"{xs[0]:.1f}\" y=\"{h - 4}\" class=\"axis\">{esc(first[0])}</text>"
        f"<text x=\"{xs[-1]:.1f}\" y=\"{h - 4}\" class=\"axis\" text-anchor=\"end\">{esc(last[0])}</text>"
        f"<text x=\"{xs[0]:.1f}\" y=\"{max(ys[0] - 10, 14):.1f}\" class=\"lbl\">{esc(fmt(first[1]))}</text>"
        f"<text x=\"{xs[-1]:.1f}\" y=\"{max(ys[-1] - 10, 14):.1f}\" class=\"lbl\" text-anchor=\"end\">{esc(fmt(last[1]))}</text>"
    )
    rows = "".join(f"<tr><td>{esc(l)}</td><td>{esc(fmt(v))}</td></tr>" for l, v in pts)
    return (
        f"<svg class=\"spark\" viewBox=\"0 0 {w} {h}\" role=\"img\" aria-label=\"Trend from {esc(first[0])} to {esc(last[0])}\">"
        f"<line class=\"base\" x1=\"{pad}\" x2=\"{w - pad}\" y1=\"{h - pad}\" y2=\"{h - pad}\"/>"
        f"<path class=\"line\" d=\"{path}\"/>{dots}{labels}</svg>"
        f"<details class=\"values\"><summary>Show values</summary><table>{rows}</table></details>"
    )


def bars(items):
    """items: [(label, count)] -> single-series horizontal bars with direct value labels."""
    if not items:
        return ""
    top = max(c for _, c in items) or 1
    rows = "".join(
        f"<div class=\"bar-row\" title=\"{esc(l)}: {c:,}\"><div class=\"bar-label\">{esc(l)}</div>"
        f"<div class=\"bar-track\"><div class=\"bar\" style=\"width:{c / top * 100:.1f}%\"></div></div>"
        f"<div class=\"bar-val\">{c:,}</div></div>"
        for l, c in items
    )
    return f"<div class=\"bars\">{rows}</div>"


# ---------- load + index ----------

props = load("properties")
assess = load("assessments")
viols = load("violations")
permits = load("permits")
reqs = load("requests_311")
lics = load("licenses")
transfers = load("transfers")
with open(os.path.join(RAW, "fetched_at.txt")) as f:
    FETCHED = f.read().strip()
TODAY = dt.date.fromisoformat(FETCHED)


def days_ago(s):
    try:
        return (TODAY - dt.date.fromisoformat(s[:10])).days
    except (TypeError, ValueError):
        return 10**6


by_parcel = {p["parcel_number"]: p for p in props}
addr_to_parcels = collections.defaultdict(list)
for p in props:
    addr_to_parcels[norm_addr(p["location"])].append(p["parcel_number"])

assess_by = collections.defaultdict(dict)
for a in assess:
    assess_by[a["parcel_number"]][a["year"]] = a["market_value"]

viol_by = collections.defaultdict(list)
for v in viols:
    viol_by[v["opa_account_num"]].append(v)
permit_by = collections.defaultdict(list)
for pm in permits:
    permit_by[pm["opa_account_num"]].append(pm)
SALE_TYPES = {"DEED", "DEED SHERIFF", "SHERIFF'S DEED", "DEED MISCELLANEOUS TAXABLE",
              "MISCELLANEOUS DEED TAXABLE", "DEED RTT - OTHER", "DEED LAND BANK"}
_seen_docs = set()
transfer_by = collections.defaultdict(list)
for t in sorted(transfers, key=lambda t: t["display_date"] or "", reverse=True):
    if t["document_id"] in _seen_docs or not t["opa_account_num"]:
        continue
    _seen_docs.add(t["document_id"])
    transfer_by[t["opa_account_num"]].append(t)


def is_sale(t):
    return t["document_type"].strip() in SALE_TYPES and (t["total_consideration"] or 0) >= 1000


def transfer_kind(t):
    dtp = t["document_type"].strip()
    if "SHERIFF" in dtp:
        return "Sheriff sale"
    if "CONDEMNATION" in dtp:
        return "Condemnation"
    if "LAND BANK" in dtp:
        return "Land bank transfer"
    if "ADVERSE" in dtp:
        return "Adverse possession"
    if "DECEASED" in dtp:
        return "Estate transfer"
    return "Sale" if is_sale(t) else "Nominal transfer"


def transfer_price(t):
    if not is_sale(t):
        return "<span class=\"muted\">No sale price</span>"
    n = t["property_count"] or 1
    return money(t["total_consideration"]) + (f" <span class=\"muted\">for {n} properties</span>" if n > 1 else "")


def last_sale(pid, p):
    """Most recent priced deed from the transfer records, falling back to the OPA sale fields."""
    sales = [t for t in transfer_by.get(pid, []) if is_sale(t)]
    if sales and day(sales[0]["display_date"]) >= day(p["sale_date"]):
        t = sales[0]
        return t["total_consideration"], t["display_date"], (t["property_count"] or 1)
    if (p["sale_price"] or 0) >= 1000:
        return p["sale_price"], p["sale_date"], 1
    return None, p["sale_date"], 1


req_by_addr = collections.defaultdict(list)
for r in reqs:
    req_by_addr[norm_addr(r["address"])].append(r)

rental_by = collections.defaultdict(list)
food = []
sidewalk_by_parcel = collections.defaultdict(list)
for l in lics:
    if l["licensetype"] == "Rental":
        rental_by[l["opa_account_num"]].append(l)
    elif l["licensetype"] == "Sidewalk Cafe":
        sidewalk_by_parcel[l["opa_account_num"]].append(l)
    elif l["licensetype"] in FOOD_TYPES:
        food.append(l)
food_by_parcel = collections.defaultdict(list)
for l in food:
    food_by_parcel[l["opa_account_num"]].append(l)


def prop_url(parcel, depth):
    return f"{'../' * depth}p/{parcel}.html"


def rest_url(licnum, depth):
    return f"{'../' * depth}r/{licnum}.html"


def prop_title(p):
    t = title_case(p["location"])
    return f"{t}, Unit {p['unit'].lstrip('0') or p['unit']}" if p.get("unit") else t


# ---------- page sections ----------

def violations_section(vs, depth):
    vs = sorted(vs, key=lambda v: v["violationdate"] or "", reverse=True)
    open_n = sum(v["simplifiedviolationstatus"] == "Open" for v in vs)
    rows = [
        [
            pretty_date(v["violationdate"]),
            esc(title_case(clean(v["violationcodetitle"]))),
            f"<span class=\"pill {'open' if v['simplifiedviolationstatus'] == 'Open' else 'closed'}\">{esc(v['simplifiedviolationstatus'] or 'Unknown')}</span>",
        ]
        for v in vs[:60]
    ]
    more = f"<p class=\"muted\">Showing the 60 most recent of {len(vs):,}.</p>" if len(vs) > 60 else ""
    return (
        f"<section><h2>Code violations <span class=\"count\">{len(vs):,} total, {open_n} open</span></h2>"
        + table(["Date", "Violation", "Status"], rows, "No code violations on record.")
        + more + "</section>"
    )


def sales_section(ts):
    rows = [[pretty_date(t["display_date"]), esc(transfer_kind(t)), transfer_price(t)] for t in ts[:40]]
    n_sales = sum(is_sale(t) for t in ts)
    return (
        f"<section><p class=\"eyebrow dark\">Deed records</p><h2>Sale history <span class=\"count\">{n_sales} sale{'s' if n_sales != 1 else ''}, {len(ts)} deed{'s' if len(ts) != 1 else ''}</span></h2>"
        + table(["Date", "Type", "Price"], rows, "No deeds on record for this parcel.")
        + "<p class=\"muted small-note\">From Department of Records deed filings. Nominal transfers, such as between family members, have no sale price. Recent sales can take a few weeks to appear.</p>"
        + "</section>"
    )


def permits_section(ps):
    ps = sorted(ps, key=lambda x: x["permitissuedate"] or "", reverse=True)
    rows = [
        [
            pretty_date(x["permitissuedate"]),
            esc(title_case(x["permitdescription"] or x["permittype"])),
            esc(title_case(clean(x["typeofwork"]))),
            esc(clean(x["approvedscopeofwork"])[:180]),
        ]
        for x in ps[:40]
    ]
    return (
        f"<section><h2>Building permits <span class=\"count\">{len(ps):,}</span></h2>"
        + table(["Issued", "Permit", "Work", "Scope"], rows, "No permits on record.")
        + "</section>"
    )


def requests_section(rs):
    rs = sorted(rs, key=lambda x: x["requested_datetime"] or "", reverse=True)
    rows = [
        [pretty_date(x["requested_datetime"]), esc(x["service_name"]), esc(x["status"])]
        for x in rs[:40]
    ]
    return (
        f"<section><h2>311 requests, last 3 years <span class=\"count\">{len(rs):,}</span></h2>"
        + table(["Date", "Request", "Status"], rows, "No 311 requests at this address in the last 3 years.")
        + "</section>"
    )


def official_links(address):
    q = esc(address.replace(" ", "%20"))
    return (
        "<section class=\"links\"><h2>Official sources</h2><ul>"
        f"<li><a href=\"https://atlas.phila.gov/{q}\" rel=\"nofollow\">City of Philadelphia Atlas record</a></li>"
        "<li><a href=\"https://www.phila.gov/services/permits-violations-licenses/get-a-license/business-licenses/food-businesses/look-up-a-food-safety-inspection-report/\" rel=\"nofollow\">Food safety inspection lookup</a></li>"
        "</ul></section>"
    )


# ---------- property pages ----------

search_index = []
for p in props:
    pid = p["parcel_number"]
    title = prop_title(p)
    hood = p["hood"]
    zip5 = (p.get("zip_code") or "")[:5]
    has_geo = p["lat"] is not None and p["lon"] is not None
    search_index.append([pid, title, round(p["lat"], 5) if has_geo else None, round(p["lon"], 5) if has_geo else None, HOODS.index(hood)])
    years = assess_by.get(pid, {})
    trend = [(y, years[y]) for y in sorted(years)]
    vs, ps = viol_by.get(pid, []), permit_by.get(pid, [])
    rs = req_by_addr.get(norm_addr(p["location"]), [])
    rentals = rental_by.get(pid, [])
    active_rental = [r for r in rentals if r["licensestatus"] == "Active"]
    open_v = sum(v["simplifiedviolationstatus"] == "Open" for v in vs)

    facts = [
        ("Property type", title_case(p["category_code_description"])),
        ("Building", title_case(p["building_code_description_new"])),
        ("Year built", p["year_built"]),
        ("Livable area", f"{p['total_livable_area']:,.0f} sq ft" if p["total_livable_area"] else ""),
        ("Bedrooms", p["number_of_bedrooms"]),
        ("Bathrooms", p["number_of_bathrooms"]),
        ("Stories", p["number_stories"]),
        ("Zoning", p["zoning"]),
        ("Owner of record", owner_label(p["owner_1"])),
        ("Parcel number", pid),
    ]
    facts_html = "<dl class=\"facts\">" + "".join(
        f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in facts if v not in (None, "", 0)
    ) + "</dl>"

    if active_rental:
        units = sum((r["numberofunits"] or 0) for r in active_rental)
        rental_html = f"<p><span class=\"pill good\">Active rental license</span> {units or 'Unknown'} licensed unit(s).</p>"
    elif rentals:
        rental_html = "<p><span class=\"pill warn\">Rental license inactive</span> A rental license existed here but is not currently active.</p>"
    else:
        rental_html = "<p class=\"muted\">No rental license on record.</p>"

    biz = food_by_parcel.get(pid, [])
    biz_html = ""
    if biz:
        items = "".join(
            f"<li><a href=\"{rest_url(b['licensenum'], 1)}\">{esc(display_name(b))}</a> "
            f"<span class=\"muted\">({esc(b['licensestatus'])})</span></li>"
            for b in sorted(biz, key=lambda b: b["initialissuedate"] or "", reverse=True)
        )
        biz_html = f"<section><h2>Food businesses at this address</h2><ul>{items}</ul></section>"

    ls_price, ls_date, ls_n = last_sale(pid, p)
    deeds = transfer_by.get(pid, [])
    top = hero(
        title_case(p["category_code_description"]) or "Property",
        title, f"{esc(hood)}, Philadelphia, PA {esc(zip5)}",
        badges([
            ("bad" if open_v else "good", f"{open_v} open violation{'s' if open_v != 1 else ''}" if open_v else "No open violations"),
            ("good", "Active rental license") if active_rental else (("warn", "Rental license inactive") if rentals else ("neutral", "")),
            ("neutral", f"Built {p['year_built']}" if p["year_built"] and p["year_built"] != "0" else ""),
            ("neutral", f"{len(biz)} food business{'es' if len(biz) != 1 else ''}" if biz else ""),
        ]),
        crumb="<a href=\"../records/index.html\">Records</a> <span>/</span> " + esc(hood),
    )
    body = (
        "<div class=\"stats lift\">"
        + stat("Assessed value", money(p["market_value"]), "City assessment")
        + stat("Last sale", money(ls_price) + (f" ({ls_n} props)" if ls_n > 1 else "") if ls_price else "No priced sale", pretty_date(ls_date))
        + stat("Open violations", f"{open_v}", tone="alert" if open_v else "")
        + stat("Permits on record", f"{len(ps)}")
        + "</div>"
        + (f"<section><h2>Assessed value over time</h2>{sparkline(trend)}</section>" if len(trend) > 1 else "")
        + sales_section(deeds)
        + (f"<section><p class=\"eyebrow dark\">Within walking distance</p><h2>What's nearby</h2>"
           f"<div class=\"nearby-mini\" data-lat=\"{p['lat']}\" data-lon=\"{p['lon']}\"><p class=\"muted\">Loading nearby places...</p></div>"
           f"<p><a class=\"btn ghost\" href=\"../index.html?a={pid}\">See everything nearby on a map</a></p></section>" if has_geo else "")
        + f"<section><h2>Details</h2>{facts_html}</section>"
        + f"<section><h2>Rental license</h2>{rental_html}</section>"
        + biz_html
        + violations_section(vs, 1)
        + permits_section(ps)
        + requests_section(rs)
        + official_links(p["location"])
    )
    write(f"p/{pid}.html", page(title, body, 1, top=top, tab="records", description=f"{title}, {hood}, Philadelphia: what's nearby, assessed value, sale history, code violations, building permits, rental license and 311 requests."))


# ---------- restaurant pages ----------

def is_active(l):
    return l["licensestatus"] == "Active"


food_by_addr = collections.defaultdict(list)
for l in food:
    food_by_addr[norm_addr(l["address"])].append(l)


def years_span(l):
    a = (l["initialissuedate"] or "")[:4]
    b = "now" if is_active(l) else (l["inactivedate"] or l["expirationdate"] or "")[:4]
    return f"{a} to {b}" if a else ""


for l in food:
    pid = l["opa_account_num"]
    name = display_name(l)
    p = by_parcel.get(pid)
    addr = title_case(l["address"])
    vs = viol_by.get(pid, [])
    rs = req_by_addr.get(norm_addr(l["address"]), [])
    sanitation = [r for r in rs if re.search(r"rubbish|sanitation|dumping|rodent|maintenance", r["service_name"] or "", re.I)]
    cafe = sidewalk_by_parcel.get(pid, [])
    status_pill = "good" if is_active(l) else "warn"
    since = days_ago(l["initialissuedate"])
    others = sorted([o for o in food_by_addr[norm_addr(l["address"])] if o["licensenum"] != l["licensenum"]],
                    key=lambda o: o["initialissuedate"] or "", reverse=True)
    other_rows = [[f"<a href=\"{rest_url(o['licensenum'], 1)}\">{esc(display_name(o))}</a>", esc(years_span(o)), esc(o["licensestatus"])] for o in others]
    maps_q = urllib.parse.quote(f"{name if not name.startswith('Food business at') else ''} {l['address']} Philadelphia PA {(l.get('zip') or '')[:5]}".strip())
    licensed_as = ""
    legal = re.sub(r'\s*\([^()]*\)\s*$', '', l['business_name'] or '')
    if l.get("legalentitytype") != "Individual" and not name.startswith("Food business at") and not looks_like_person(legal):
        licensed_as = f"<p>Licensed as {esc(title_case(legal))}.</p>"
    kind = "Restaurant, 30+ seats" if "30+" in l["licensetype"] else ("Restaurant" if l["licensetype"] == "Food Preparing and Serving" else l["licensetype"])
    has_cafe = any(is_active(c) for c in cafe)
    top = hero(
        kind, name, f"{esc(addr)}, {esc(l['hood'])}, Philadelphia",
        badges([
            ("good" if is_active(l) else "warn", "Licensed and active" if is_active(l) else f"License {l['licensestatus'].lower()}"),
            ("neutral", f"Since {l['initialissuedate'][:4]}" if l["initialissuedate"] else ""),
            ("neutral", "Sidewalk cafe" if has_cafe else ""),
            ("new", "New this year" if since <= 365 else ""),
        ]),
        crumb="<a href=\"../restaurants/index.html\">Restaurants</a> <span>/</span> " + esc(name),
    )
    body = (
        "<div class=\"stats lift\">"
        + stat("License status", l["licensestatus"])
        + stat("License first issued", pretty_date(l["initialissuedate"]), f"{since // 365} yr {since % 365 // 30} mo ago" if since < 10**5 else "")
        + stat("Type", kind)
        + stat("Sidewalk cafe", "Yes" if has_cafe else "No")
        + "</div>"
        + f"<section><h2>License</h2><p><span class=\"pill {status_pill}\">{esc(l['licensestatus'])}</span></p>{licensed_as}"
        + (f"<p class=\"muted\">License went inactive {pretty_date(l['inactivedate'])}. That can mean a closure or a lapsed renewal.</p>" if l["inactivedate"] else "")
        + "</section>"
        + "<section><h2>Health inspections</h2><p>The city publishes inspection reports through its own lookup tool. "
        "<a href=\"https://www.phila.gov/services/permits-violations-licenses/get-a-license/business-licenses/food-businesses/look-up-a-food-safety-inspection-report/\" rel=\"nofollow\">Search this restaurant's inspection reports</a>.</p></section>"
        + f"<section><h2>Other food businesses at this address <span class=\"count\">{len(others)}</span></h2>"
        + table(["Name", "Licensed", "Status"], other_rows, "No other food licenses on record at this address.")
        + "</section>"
        + f"<section><h2>Sanitation-related 311 requests at this address <span class=\"count\">{len(sanitation)}</span></h2>"
        + table(["Date", "Request", "Status"], [[pretty_date(r["requested_datetime"]), esc(r["service_name"]), esc(r["status"])] for r in sorted(sanitation, key=lambda r: r["requested_datetime"], reverse=True)[:25]], "None in the last 3 years.")
        + "</section>"
        + violations_section(vs, 1)
        + "<section class=\"links\"><h2>More</h2><ul>"
        + f"<li><a href=\"https://www.google.com/maps/search/?api=1&query={maps_q}\" rel=\"nofollow\">Map, hours and reviews on Google Maps</a></li>"
        + (f"<li><a href=\"{prop_url(pid, 1)}\">Full property record for {esc(addr)}</a></li>" if p else "")
        + "</ul></section>"
    )
    write(f"r/{l['licensenum']}.html", page(name, body, 1, top=top, tab="restaurants", description=f"{name} at {addr}, {l['hood']}, Philadelphia: license history, health inspection lookup, past businesses at this address, code violations and 311 requests."))


# Restaurant directory (institutions such as schools are listed separately)
dining = [l for l in food if not is_institution(l)]
inst = sorted([l for l in food if is_institution(l) and is_active(l)], key=lambda l: display_name(l).lower())
active = sorted({(display_name(l).lower(), norm_addr(l["address"])): l for l in sorted(dining, key=lambda l: l["initialissuedate"] or "") if is_active(l)}.values(), key=lambda l: display_name(l).lower())
new_12 = sorted([l for l in dining if days_ago(l["initialissuedate"]) <= 365], key=lambda l: l["initialissuedate"], reverse=True)
gone_12 = sorted([l for l in dining if l["inactivedate"] and days_ago(l["inactivedate"]) <= 365 and not is_active(l)], key=lambda l: l["inactivedate"], reverse=True)


def rest_rows(ls, date_key):
    return [
        [f"<a href=\"{rest_url(l['licensenum'], 1)}\">{esc(display_name(l))}</a>", esc(title_case(l["address"])), pretty_date(l[date_key])]
        for l in ls
    ]


def rest_cards(ls, date_key, label, kind):
    if not ls:
        return "<p class=\"muted\">None.</p>"
    return "<div class=\"cards\">" + "".join(
        f"<a class=\"card {kind}\" href=\"{rest_url(l['licensenum'], 1)}\">"
        f"<span class=\"card-date\">{label} {pretty_date(l[date_key])}</span>"
        f"<span class=\"card-name\">{esc(display_name(l))}</span>"
        f"<span class=\"card-addr\">{esc(title_case(l['address']))}, {esc(l['hood'])}</span></a>"
        for l in ls
    ) + "</div>"


def rest_li(ls):
    return "".join(
        f"<li data-name=\"{esc((display_name(l) + ' ' + title_case(l['address'])).lower())}\" data-hood=\"{esc(l['hood'])}\"><a href=\"{rest_url(l['licensenum'], 1)}\">{esc(display_name(l))}</a>"
        f"<span class=\"muted\"> {esc(title_case(l['address']))}</span></li>"
        for l in ls
    )


rest_top = hero(
    "Eat and drink", "Restaurants and food spots",
    f"Every food license the city has on file in {AREA}, with openings and closures tracked from license dates.",
    "<div class=\"search-wrap\">" + SEARCH_ICON
    + "<input id=\"rest-search\" class=\"search big\" placeholder=\"Search a restaurant, cafe or street, e.g. Frankford Ave\" autocomplete=\"off\" aria-label=\"Search restaurants\">"
    + "<ul id=\"rest-results\" class=\"results\"></ul></div>",
)
# Active licenses first, so a current spot comes up before an old license with the same name.
rest_index = [
    [l["licensenum"], display_name(l), title_case(l["address"]), HOODS.index(l["hood"]) if l["hood"] in HOODS else 0, 1 if is_active(l) else 0]
    for l in sorted(food, key=lambda l: (not is_active(l), display_name(l).lower()))
]
body = (
    "<div class=\"stats lift\">"
    + stat("Active food businesses", f"{len(active)}")
    + stat("New in last 12 months", f"{len(new_12)}", tone="fresh")
    + stat("Went inactive, last 12 months", f"{len(gone_12)}", "Closure or lapsed renewal")
    + "</div>"
    + "<section><p class=\"eyebrow dark\">Just opened</p><h2>New in the last 12 months</h2>" + rest_cards(new_12, "initialissuedate", "Opened", "new") + "</section>"
    + "<section><p class=\"eyebrow dark\">Recently closed</p><h2>Licenses that went inactive</h2><p class=\"muted\">An inactive license can mean a closure or a lapsed renewal.</p>" + rest_cards(gone_12, "inactivedate", "Inactive", "gone") + "</section>"
    + "<section><p class=\"eyebrow dark\">Directory</p><h2>All active food businesses</h2><div class=\"filter-row\"><input id=\"rest-filter\" class=\"search\" placeholder=\"Filter by name or street\" aria-label=\"Filter restaurants by name or street\">"
    + "<div class=\"seg\" id=\"hood-filter\" role=\"group\" aria-label=\"Neighborhood\"><button class=\"on\" data-hood=\"\">All</button>"
    + "".join(f"<button data-hood=\"{esc(h)}\">{esc(h)}</button>" for h in HOODS) + "</div></div>"
    + f"<ul class=\"cols\" id=\"rest-list\">{rest_li(active)}</ul></section>"
    + f"<section><h2>Schools and institutions with food licenses <span class=\"count\">{len(inst)}</span></h2><ul class=\"cols\">{rest_li(inst)}</ul></section>"
)
write("restaurants/index.html", page("Restaurants", body, 1, top=rest_top, tab="restaurants", description=f"Restaurants in {AREA}, Philadelphia: new openings, closures, licenses, health inspection lookups and violations."))


# ---------- records tab ----------

open_viol = [v for v in viols if v["simplifiedviolationstatus"] == "Open"]
recent_viol = sorted({(v["opa_account_num"], day(v["violationdate"]), v["violationcodetitle"]): v for v in viols if days_ago(v["violationdate"]) <= 30}.values(), key=lambda v: v["violationdate"], reverse=True)
recent_perm = sorted([x for x in permits if days_ago(x["permitissuedate"]) <= 30], key=lambda x: x["permitissuedate"], reverse=True)
req_30 = [r for r in reqs if days_ago(r["requested_datetime"]) <= 30]
req_365 = [r for r in reqs if days_ago(r["requested_datetime"]) <= 365]
top_req = collections.Counter(r["service_name"] for r in req_365).most_common(10)
recent_sales = sorted(
    [t for ts in transfer_by.values() for t in ts
     if is_sale(t) and (t["property_count"] or 1) == 1 and t["opa_account_num"] in by_parcel and days_ago(t["display_date"]) <= 365],
    key=lambda t: t["display_date"], reverse=True,
)

sf = [p["parcel_number"] for p in props if p["category_code_description"] == "SINGLE FAMILY"]
years_all = sorted({y for d in assess_by.values() for y in d})
median_trend = []
for y in years_all:
    vals = [assess_by[pid][y] for pid in sf if assess_by[pid].get(y)]
    if len(vals) > 500:
        median_trend.append((y, statistics.median(vals)))


def link_or_text(pid, text, depth=1):
    return f"<a href=\"{prop_url(pid, depth)}\">{esc(text)}</a>" if pid in by_parcel else esc(text)


def hood_rows():
    rows = []
    latest = years_all[-1] if years_all else None
    for h in HOODS:
        hp = [p for p in props if p["hood"] == h]
        sf_vals = [assess_by[p["parcel_number"]].get(latest) for p in hp if p["category_code_description"] == "SINGLE FAMILY"]
        sf_vals = [v for v in sf_vals if v]
        rows.append([
            f"<b>{esc(h)}</b>",
            f"{len(hp):,}",
            money(statistics.median(sf_vals)) if len(sf_vals) > 50 else "n/a",
            f"{sum(v['hood'] == h for v in open_viol):,}",
            f"{sum(r['hood'] == h for r in req_30):,}",
            f"{sum(l['hood'] == h for l in active):,}",
        ])
    return rows


viol_rows = [[pretty_date(v["violationdate"]), link_or_text(v["opa_account_num"], title_case(v["address"])), esc(v["hood"]), esc(title_case(clean(v["violationcodetitle"])))] for v in recent_viol[:25]]
perm_rows = [[pretty_date(x["permitissuedate"]), link_or_text(x["opa_account_num"], title_case(x["address"])), esc(x["hood"]), esc(title_case(clean(x["typeofwork"]) or x["permitdescription"]))] for x in recent_perm[:25]]
sale_rows = [[pretty_date(t["display_date"]), link_or_text(t["opa_account_num"], prop_title(by_parcel[t["opa_account_num"]])), esc(t["hood"]), money(t["total_consideration"])] for t in recent_sales[:25]]


def search_box(placeholder, mode=""):
    return (
        f"<div class=\"search-wrap\">{SEARCH_ICON}"
        f"<input id=\"addr-search\" class=\"search big\" placeholder=\"{esc(placeholder)}\" autocomplete=\"off\" aria-label=\"Search an address\"{f' data-mode=\"{mode}\"' if mode else ''}>"
        "<ul id=\"addr-results\" class=\"results\"></ul></div>"
    )


# ---------- demographics ----------

DEMO_PATH = os.path.join(ROOT, "data", "demographics.json")
demo = None
if os.path.exists(DEMO_PATH):
    with open(DEMO_PATH, encoding="utf-8") as f:
        demo = json.load(f)


def _in_ring(x, y, ring):
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _in_polys(x, y, polys):
    return any(_in_ring(x, y, poly[0]) and not any(_in_ring(x, y, h) for h in poly[1:]) for poly in polys)


def _pct(a, b):
    return round(100 * a / b, 1) if a is not None and b else None


def derive(s):
    """Raw ACS counts and medians -> the shares and medians the site shows."""
    g = lambda k: s.get(k)
    degree = sum(g(k) or 0 for k in ("ba", "ma", "prof", "phd")) if g("edu_base") else None
    active_travel = (g("walked") or 0) + (g("bike") or 0) if g("workers") else None
    out = {
        "pop": g("pop"), "age": g("age"),
        "income": g("income"), "income_moe": g("income_moe"),
        "rent": g("rent"), "rent_moe": g("rent_moe"),
        "value": g("value"), "value_moe": g("value_moe"),
        "renters": _pct(g("renters"), g("hh_tenure")),
        "kids": _pct(g("kids"), g("hh")),
        "alone": _pct(g("alone"), g("hh_type")),
        "degree": _pct(degree, g("edu_base")),
        "no_car": _pct(g("no_car"), g("hh_veh")),
        "transit": _pct(g("transit"), g("workers")),
        "walkbike": _pct(active_travel, g("workers")),
        "wfh": _pct(g("wfh"), g("workers")),
        "drove": _pct(g("drove"), g("workers")),
    }
    return {k: (round(v, 1) if isinstance(v, float) else v) for k, v in out.items() if v is not None}


COUNT_KEYS = ["pop", "hh_tenure", "renters", "hh", "kids", "hh_type", "alone", "edu_base", "ba", "ma", "prof", "phd",
              "workers", "drove", "transit", "bike", "walked", "wfh", "hh_veh", "no_car"]
# Medians can't be added up across tracts; neighborhoods get a household-weighted
# average of tract medians instead, weighted by the households each median describes.
MEDIAN_WEIGHT = {"income": lambda s: s.get("hh_tenure"), "rent": lambda s: s.get("renters"),
                 "value": lambda s: (s.get("hh_tenure") or 0) - (s.get("renters") or 0), "age": lambda s: s.get("pop")}

demo_tracts, demo_hoods, demo_city = [], {}, {}
if demo:
    demo_city = derive(demo["city"])
    located = [(float(p["lon"]), float(p["lat"]), p["hood"]) for p in props if p.get("lat") is not None and p.get("hood")]
    sums = {h: collections.Counter() for h in HOODS}
    med = {h: {k: [0.0, 0.0] for k in MEDIAN_WEIGHT} for h in HOODS}
    for t in demo["tracts"]:
        if not t["geoid"].startswith("42101") or not t["s"].get("pop"):
            continue
        xs = [c[0] for poly in t["poly"] for c in poly[0]]
        ys = [c[1] for poly in t["poly"] for c in poly[0]]
        box = (min(xs), min(ys), max(xs), max(ys))
        per = collections.Counter(h for x, y, h in located
                                  if box[0] <= x <= box[2] and box[1] <= y <= box[3] and _in_polys(x, y, t["poly"]))
        total = sum(per.values())
        if not total:
            continue
        # Each tract counts toward a neighborhood by the share of its parcels inside it.
        for h, n in per.items():
            w = n / total
            for k in COUNT_KEYS:
                sums[h][k] += w * (t["s"].get(k) or 0)
            for k, weight in MEDIAN_WEIGHT.items():
                v, wt = t["s"].get(k), weight(t["s"])
                if v is not None and wt:
                    med[h][k][0] += w * wt * v
                    med[h][k][1] += w * wt
        demo_tracts.append({"n": t["name"], "h": per.most_common(1)[0][0], "p": t["poly"], "d": derive(t["s"])})
    for h in HOODS:
        agg = {k: round(v) for k, v in sums[h].items()}
        for k, (num, den) in med[h].items():
            if den:
                agg[k] = round(num / den, 1) if k == "age" else round(num / den, -2 if k == "value" else 0)
        demo_hoods[h] = derive(agg)
        for k in ("income_moe", "rent_moe", "value_moe"):
            demo_hoods[h].pop(k, None)

# (key, label, kind) shared with app.js for the home page card.
DEMO_ROWS = [
    ("pop", "People", "count"), ("age", "Median age", "age"),
    ("income", "Median household income", "money"), ("rent", "Median rent", "money"),
    ("value", "Median home value", "money"), ("renters", "Households that rent", "pct"),
    ("kids", "Households with kids", "pct"), ("alone", "People living alone", "pct"),
    ("degree", "Adults with a bachelor's degree", "pct"), ("no_car", "Households without a car", "pct"),
    ("transit", "Commute by transit", "pct"), ("walkbike", "Walk or bike to work", "pct"),
    ("wfh", "Work from home", "pct"), ("drove", "Drive alone to work", "pct"),
]


def demo_fmt(v, kind):
    if v is None:
        return "n/a"
    if kind == "money":
        return f"${v:,.0f}"
    if kind == "pct":
        return f"{v:.0f}%"
    if kind == "age":
        return f"{v:.0f}"
    return f"{v:,.0f}"


def demo_table():
    if not demo_hoods:
        return ""
    rows = [[esc(label)] + [demo_fmt(demo_hoods[h].get(k), kind) for h in HOODS] + [demo_fmt(demo_city.get(k), kind)]
            for k, label, kind in DEMO_ROWS]
    rows[0][-1] = demo_fmt(demo_city.get("pop"), "count")
    return (
        "<section><p class=\"eyebrow dark\">Who lives here</p><h2>Neighborhoods compared with Philadelphia</h2>"
        + table([""] + HOODS + ["Philadelphia"], rows)
        + f"<p class=\"muted small-note\">U.S. Census Bureau, American Community Survey {esc(demo['years'])} 5-year estimates. "
        "Neighborhood figures combine census tracts, each counted by the share of its parcels inside the neighborhood. "
        "Income, rent and home value for neighborhoods are household-weighted averages of tract medians. "
        "Race and ethnicity are left out on purpose, since this site is often used to choose where to live.</p></section>"
    )


rec_top = hero(
    "Fishtown · Northern Liberties · East Kensington", "Property records, address by address",
    "Code violations, permits, assessed values, sale history, rental licenses and 311 requests for every property in the three neighborhoods.",
    search_box("Search an address, e.g. 1500 Frankford Ave")
    + "<div class=\"chips\"><span>Try</span>"
    "<button class=\"chip\" data-q=\"frankford ave\">Frankford Ave</button>"
    "<button class=\"chip\" data-q=\"n 2nd st\">N 2nd St</button>"
    "<button class=\"chip\" data-q=\"e girard ave\">Girard Ave</button>"
    "<button class=\"chip\" data-q=\"e norris st\">Norris St</button></div>",
)
rec_body = (
    "<div class=\"stats lift\">"
    + stat("Properties", f"{len(props):,}")
    + stat("Open code violations", f"{len(open_viol):,}", tone="alert")
    + stat("311 requests, last 30 days", f"{len(req_30):,}")
    + stat("Active food businesses", f"{len(active)}")
    + "</div>"
    + "<section><p class=\"eyebrow dark\">Side by side</p><h2>By neighborhood</h2>"
    + table(["Neighborhood", "Properties", f"Median single-family assessment ({years_all[-1] if years_all else ''})", "Open violations", "311, last 30 days", "Active food businesses"], hood_rows())
    + "</section>"
    + "<div class=\"grid-2\">"
    + (f"<section><p class=\"eyebrow dark\">Home values</p><h2>Median assessed value, single-family homes</h2>{sparkline(median_trend)}</section>" if median_trend else "")
    + f"<section><p class=\"eyebrow dark\">What neighbors report</p><h2>Top 311 requests, last 12 months</h2>{bars(top_req)}</section>"
    + "</div>"
    + demo_table()
    + "<section class=\"promo\"><div><p class=\"eyebrow dark\">Eat and drink</p><h2>"
    + f"{len(new_12)} new restaurants and food spots opened this year</h2><p class=\"muted\">See what opened, what closed and what used to be at every address.</p></div>"
    + "<a class=\"btn\" href=\"../restaurants/index.html\">Browse restaurants</a></section>"
    + "<section><h2>Most recent recorded sales</h2><p class=\"muted\">From Department of Records deed filings, which usually run a few weeks to two months behind the actual sale.</p>" + table(["Date", "Address", "Neighborhood", "Price"], sale_rows, "No recorded sales in the last year.") + "</section>"
    + "<section><h2>New code violations, last 30 days</h2>" + table(["Date", "Address", "Neighborhood", "Violation"], viol_rows) + "</section>"
    + "<section><h2>New building permits, last 30 days</h2>" + table(["Date", "Address", "Neighborhood", "Work"], perm_rows) + "</section>"
)

# ---------- nearby (home) ----------

with open(os.path.join(RAW, "places.json"), encoding="utf-8") as f:
    places = json.load(f)
with open(os.path.join(ROOT, "data", "boundaries.json"), encoding="utf-8") as f:
    boundaries = json.load(f)["neighborhoods"]


# Example buttons: a home near a landmark corner in each neighborhood.
ANCHORS = {"Fishtown": (39.9706, -75.1336),            # Frankford Ave and Girard Ave
           "Northern Liberties": (39.9649, -75.1418),  # 2nd St and Poplar St
           "East Kensington": (39.9815, -75.1296)}     # Frankford Ave and Norris St


def central_parcel(hood):
    cy, cx = ANCHORS[hood]
    hp = [p for p in props if p["hood"] == hood and p["lat"] and p["category_code_description"] == "SINGLE FAMILY" and not p.get("unit")]
    return min(hp, key=lambda p: (p["lat"] - cy) ** 2 + (p["lon"] - cx) ** 2)


examples = "".join(
    f"<button class=\"chip\" data-pid=\"{c['parcel_number']}\">{esc(h)}</button>"
    for h in HOODS for c in [central_parcel(h)]
)
LOCATE_ICON = ("<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><circle cx=\"12\" cy=\"12\" r=\"4\" fill=\"currentColor\"/>"
               "<path d=\"M12 2v3M12 19v3M2 12h3M19 12h3\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linecap=\"round\"/></svg>")
# Small flat illustrations for the nearby cards; app.js reuses them for the list headers.
ICONS = {
    "grocery": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#e3f4e8\"/>"
        "<rect x=\"36\" y=\"10\" width=\"7\" height=\"24\" rx=\"3.5\" fill=\"#e9b872\" transform=\"rotate(18 39 22)\"/>"
        "<circle cx=\"25\" cy=\"25\" r=\"8\" fill=\"#e8574a\"/><path d=\"M25 17c1-4 5-5 7-4-1 3-4 5-7 4z\" fill=\"#3fae5f\"/>"
        "<path d=\"M14 32h36l-4 17a4 4 0 0 1-4 3H22a4 4 0 0 1-4-3z\" fill=\"#c98a4b\"/>"
        "<rect x=\"12\" y=\"29\" width=\"40\" height=\"5\" rx=\"2.5\" fill=\"#a96d34\"/>"
        "<path d=\"M24 38v10M32 38v10M40 38v10\" stroke=\"#a96d34\" stroke-width=\"2\" stroke-linecap=\"round\"/></svg>"),
    "pharmacy": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#fde6ec\"/>"
        "<g transform=\"rotate(-35 32 34)\"><rect x=\"14\" y=\"26\" width=\"36\" height=\"16\" rx=\"8\" fill=\"#fff\" stroke=\"#e0567a\" stroke-width=\"2.5\"/>"
        "<path d=\"M32 26H22a8 8 0 0 0 0 16h10z\" fill=\"#e0567a\"/><rect x=\"18\" y=\"29\" width=\"8\" height=\"3\" rx=\"1.5\" fill=\"#fff\" opacity=\".6\"/></g>"
        "<circle cx=\"47\" cy=\"17\" r=\"8\" fill=\"#2f9e5b\"/><path d=\"M47 13v8M43 17h8\" stroke=\"#fff\" stroke-width=\"2.5\" stroke-linecap=\"round\"/></svg>"),
    "gym": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#fff0de\"/>"
        "<rect x=\"16\" y=\"32\" width=\"32\" height=\"4\" rx=\"2\" fill=\"#6b7280\"/>"
        "<rect x=\"11\" y=\"23\" width=\"8\" height=\"22\" rx=\"3\" fill=\"#f08a24\"/><rect x=\"19\" y=\"26\" width=\"5\" height=\"16\" rx=\"2\" fill=\"#f6a85a\"/>"
        "<rect x=\"45\" y=\"23\" width=\"8\" height=\"22\" rx=\"3\" fill=\"#f08a24\"/><rect x=\"40\" y=\"26\" width=\"5\" height=\"16\" rx=\"2\" fill=\"#f6a85a\"/>"
        "<path d=\"M32 13v5M25 15l2 4M39 15l-2 4\" stroke=\"#f08a24\" stroke-width=\"2.2\" stroke-linecap=\"round\"/></svg>"),
    "transit": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#e2eefb\"/>"
        "<path d=\"M32 8v6M26 8h12\" stroke=\"#374151\" stroke-width=\"2\" stroke-linecap=\"round\"/>"
        "<rect x=\"18\" y=\"14\" width=\"28\" height=\"33\" rx=\"7\" fill=\"#2f7fd1\"/>"
        "<rect x=\"22\" y=\"19\" width=\"20\" height=\"12\" rx=\"3\" fill=\"#dbeafe\"/>"
        "<rect x=\"18\" y=\"34\" width=\"28\" height=\"3\" fill=\"#f4c542\"/>"
        "<circle cx=\"24\" cy=\"41\" r=\"2.2\" fill=\"#fff7cc\"/><circle cx=\"40\" cy=\"41\" r=\"2.2\" fill=\"#fff7cc\"/>"
        "<path d=\"M23 47l-3 6M41 47l3 6M14 54h36\" stroke=\"#374151\" stroke-width=\"2.2\" stroke-linecap=\"round\"/></svg>"),
    "park": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#e6f3df\"/>"
        "<ellipse cx=\"32\" cy=\"51\" rx=\"21\" ry=\"4.5\" fill=\"#a8d891\"/>"
        "<rect x=\"29\" y=\"33\" width=\"6\" height=\"18\" rx=\"2\" fill=\"#8a5a2b\"/>"
        "<circle cx=\"23\" cy=\"30\" r=\"8\" fill=\"#4cb25f\"/><circle cx=\"41\" cy=\"30\" r=\"8\" fill=\"#4cb25f\"/><circle cx=\"32\" cy=\"22\" r=\"11\" fill=\"#3a9d4f\"/>"
        "<circle cx=\"46\" cy=\"48\" r=\"2.2\" fill=\"#f2a1c0\"/><circle cx=\"18\" cy=\"49\" r=\"1.8\" fill=\"#f4c542\"/></svg>"),
    "school": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#fff5d6\"/>"
        "<path d=\"M32 7v7\" stroke=\"#374151\" stroke-width=\"1.6\"/><path d=\"M32 7h7l-2 2.5 2 2.5h-7z\" fill=\"#2f7fd1\"/>"
        "<rect x=\"17\" y=\"28\" width=\"30\" height=\"22\" rx=\"2\" fill=\"#f6d36b\"/>"
        "<path d=\"M13 30L32 15l19 15z\" fill=\"#e8574a\" stroke=\"#e8574a\" stroke-width=\"2\" stroke-linejoin=\"round\"/>"
        "<circle cx=\"32\" cy=\"25\" r=\"3\" fill=\"#fff\"/>"
        "<rect x=\"20\" y=\"33\" width=\"6\" height=\"6\" rx=\"1\" fill=\"#fff\"/><rect x=\"38\" y=\"33\" width=\"6\" height=\"6\" rx=\"1\" fill=\"#fff\"/>"
        "<rect x=\"28\" y=\"38\" width=\"8\" height=\"12\" rx=\"1.5\" fill=\"#8a5a2b\"/></svg>"),
    "daycare": (
        "<svg viewBox=\"0 0 64 64\" aria-hidden=\"true\"><circle cx=\"32\" cy=\"32\" r=\"32\" fill=\"#efe8fb\"/>"
        "<g font-family=\"Georgia,serif\" font-weight=\"700\" font-size=\"12\" fill=\"#fff\" text-anchor=\"middle\">"
        "<rect x=\"12\" y=\"34\" width=\"18\" height=\"18\" rx=\"3\" fill=\"#8a63d2\"/><text x=\"21\" y=\"47.5\">A</text>"
        "<rect x=\"33\" y=\"34\" width=\"18\" height=\"18\" rx=\"3\" fill=\"#f08a24\"/><text x=\"42\" y=\"47.5\">B</text>"
        "<g transform=\"rotate(-8 31 24)\"><rect x=\"22\" y=\"15\" width=\"18\" height=\"18\" rx=\"3\" fill=\"#2f9e5b\"/><text x=\"31\" y=\"28.5\">C</text></g></g></svg>"),
}
# Transit first: it spans two columns so the seven cards fill two even rows of four.
SPOTS = [("transit", "Getting around", "#e2eefb"), ("grocery", "Groceries", "#e3f4e8"), ("pharmacy", "Pharmacy", "#fde6ec"),
         ("gym", "Gym", "#fff0de"), ("park", "Park", "#e6f3df"), ("school", "School", "#fff5d6"), ("daycare", "Daycare", "#efe8fb")]
home_top = hero(
    "Fishtown · Northern Liberties · East Kensington", "How close is everything?",
    "Enter an address to see the nearest grocery stores, pharmacies, gyms, transit, parks, schools and daycares.",
    search_box("Enter an address, e.g. 1200 Frankford Ave", mode="nearby")
    + f"<div class=\"chips\"><span>Try</span>{examples}"
    + f"<button class=\"chip locate\" id=\"locate\">{LOCATE_ICON}Use my location</button></div>",
)
home_body = (
    "<div id=\"nearby\">"
    + "<div class=\"spots\" id=\"nb-summary\">"
    + "".join(
        f"<div class=\"spot\" data-cat=\"{c}\" style=\"--tint:{tint}\"><div class=\"spot-icon\">{ICONS[c]}</div>"
        f"<div class=\"spot-text\"><div class=\"spot-label\">{esc(label)}</div><div class=\"spot-walk\">&nbsp;</div>"
        "<div class=\"spot-sub\"></div><div class=\"spot-extra\"></div></div></div>"
        for c, label, tint in SPOTS)
    + "</div>"
    + "<section id=\"nb-head\" class=\"nb-head\"><p class=\"eyebrow dark\">Pick an address</p>"
    + "<h2>Search above, or try one of the examples</h2>"
    + f"<p class=\"muted\">Covers every address in {AREA}. Places up to about a mile outside the neighborhoods are included, so a store just across the line still counts.</p></section>"
    + "<section id=\"nb-people\" class=\"nb-people\" hidden></section>"
    + "<div class=\"nb-grid\"><div id=\"nb-map\" class=\"nb-map\" role=\"region\" aria-label=\"Map of nearby places\"></div>"
    + "<div id=\"nb-lists\" class=\"nb-lists\"></div></div>"
    + "<p class=\"muted small-note\">Distances are straight-line. Walking times assume about 3 mph plus a little extra for street corners, so treat them as estimates. "
    "The closest school is not necessarily your assigned public school: check the "
    "<a href=\"https://www.philasd.org/schoolfinder/\" rel=\"nofollow\">School District's school finder</a>. "
    "Daycares are licensed child care centers with their Keystone STARS quality rating (1 to 4) where one exists. "
    "Grocery stores, pharmacies and gyms come from OpenStreetMap, which volunteers keep up to date, so a new opening can be missing for a while.</p>"
    + "</div>"
)
LEAFLET = (
    "<link rel=\"stylesheet\" href=\"https://unpkg.com/leaflet@1.9.4/dist/leaflet.css\" integrity=\"sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=\" crossorigin=\"\">"
    "<script src=\"https://unpkg.com/leaflet@1.9.4/dist/leaflet.js\" integrity=\"sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=\" crossorigin=\"\"></script>"
)

# ---------- about ----------

about_top = hero("About", "Where this data comes from")
about = (
    "<section class=\"prose\">"
    f"<p>Coverage is {AREA}, using the neighborhood boundaries published on OpenDataPhilly. "
    "These neighborhoods don't follow ZIP codes, so every record is matched to a neighborhood by its location. Everything refreshes automatically every week.</p>"
    "<h2>Nearby places</h2><ul>"
    "<li><b>Grocery stores, pharmacies and gyms:</b> OpenStreetMap, &copy; OpenStreetMap contributors, available under the Open Database License.</li>"
    "<li><b>Transit stops and routes:</b> SEPTA's published schedule data (GTFS). This site is not affiliated with or endorsed by SEPTA.</li>"
    "<li><b>Parks and recreation centers:</b> Philadelphia Parks and Recreation, plus a few parks the city doesn't run, from OpenStreetMap.</li>"
    "<li><b>Schools:</b> City of Philadelphia schools dataset, covering public, charter, Catholic and private schools.</li>"
    "<li><b>Daycares:</b> Pennsylvania Department of Human Services list of licensed child care centers. Family and group child care homes operate out of private residences, so they are not shown.</li>"
    "</ul>"
    "<h2>Who lives here</h2>"
    "<p>Demographics come from the U.S. Census Bureau's American Community Survey 5-year estimates, by census tract. "
    "They are survey estimates, so a single tract's numbers can be off by a fair amount; small differences between places don't mean much. "
    "Race and ethnicity are left out on purpose: this site is often used to decide where to live, and housing guides avoid steering people by who their neighbors are.</p>"
    "<h2>Property and restaurant records</h2><ul>"
    "<li><b>Properties and assessments:</b> Office of Property Assessment.</li>"
    "<li><b>Sales:</b> Department of Records deed filings (real estate transfers). Buyer and seller names are not shown.</li>"
    "<li><b>Code violations, building permits and business licenses:</b> Department of Licenses and Inspections.</li>"
    "<li><b>311 requests:</b> Philly311, last 3 years, matched to properties by street address.</li>"
    "</ul>"
    "<p>Owners are only shown when the owner is an organization, such as an LLC. Individual owners are listed as \"Private owner\".</p>"
    "<p>A food license going inactive can mean a closure or just a lapsed renewal. Health inspection reports are linked to the city's own lookup tool.</p>"
    "<p>Records can lag or contain errors. Always confirm with the official source before making decisions.</p>"
    "</section>"
)

# ---------- write ----------

write("index.html", page("How close is everything? Fishtown, Northern Liberties and East Kensington", home_body, 0, top=home_top, tab="nearby", head=LEAFLET,
                         description=f"Enter any address in {AREA}, Philadelphia to see the nearest grocery stores, pharmacies, gyms, transit, parks, schools and daycares."))
write("records/index.html", page("Property records", rec_body, 1, top=rec_top, tab="records",
                                 description=f"Look up any address in {AREA}, Philadelphia: code violations, building permits, assessed values, sale history, rental licenses and 311 requests."))
write("about.html", page("About the data", about, 0, top=about_top, tab="about"))
write("restaurants.json", json.dumps({"h": HOODS, "r": rest_index}, separators=(",", ":"), ensure_ascii=False))
write("search.json", json.dumps({"h": HOODS, "r": search_index}, separators=(",", ":")))
write("places.json", json.dumps(places, separators=(",", ":"), ensure_ascii=False))
write("demographics.json", json.dumps({"years": demo["years"] if demo else "", "city": demo_city, "hoods": demo_hoods,
                                       "tracts": demo_tracts, "rows": DEMO_ROWS}, separators=(",", ":")))
write("boundaries.json", json.dumps([{"name": b["name"], "polygons": b["polygons"]} for b in boundaries], separators=(",", ":")))
asset_src = os.path.join(ROOT, "assets")
shutil.copytree(asset_src, os.path.join(SITE, "assets"), dirs_exist_ok=True)
write(".nojekyll", "")

print(f"Built {len(props):,} property pages, {len(food):,} restaurant pages, {len(places):,} nearby places into site/")
