"""Build the static Fishtown site from data/raw/*.json into site/.

Usage: python scripts/build.py
"""
import collections
import datetime as dt
import html
import json
import os
import re
import shutil
import statistics
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
SITE = os.path.join(ROOT, "site")
SITE_NAME = "Fishtown Records"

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
    "<path d=\"M3 16c4-6 10-9 16-9 3 0 5 1 7 2l3-3v20l-3-3c-2 1-4 2-7 2-6 0-12-3-16-9z\" fill=\"currentColor\"/>"
    "<circle cx=\"20\" cy=\"14\" r=\"1.6\" fill=\"var(--navy)\"/></svg>"
)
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


def page(title, body, depth=0, description="", top=""):
    up = "../" * depth
    desc = esc(description or f"Public city records for {title}, Fishtown, Philadelphia.")
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{esc(title)} | {SITE_NAME}</title>"
        f"<meta name=\"description\" content=\"{desc}\">"
        "<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\"><link rel=\"preconnect\" href=\"https://fonts.gstatic.com\" crossorigin>"
        "<link rel=\"stylesheet\" href=\"https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Inter:wght@400;500;600&display=swap\">"
        f"<link rel=\"icon\" href=\"{up}assets/favicon.svg\" type=\"image/svg+xml\">"
        f"<link rel=\"stylesheet\" href=\"{up}assets/style.css\"></head><body>"
        "<header class=\"top\"><div class=\"wrap\">"
        f"<a class=\"brand\" href=\"{up}index.html\">{LOGO}<span>{SITE_NAME}</span></a>"
        "<nav>"
        f"<a href=\"{up}index.html\">Neighborhood</a>"
        f"<a href=\"{up}restaurants/index.html\">Restaurants</a>"
        f"<a href=\"{up}about.html\">About</a>"
        "</nav></div></header>"
        f"{top}<main class=\"wrap\">{body}</main>"
        "<footer><div class=\"wrap\">"
        f"<div class=\"foot-brand\">{LOGO}<span>{SITE_NAME}</span></div>"
        "<p>Built from City of Philadelphia open data for ZIP 19125. Records can lag or contain errors, "
        f"so check the official source before making decisions. Data refreshed {esc(pretty_date(FETCHED))}.</p>"
        "</div></footer>"
        f"<script src=\"{up}assets/app.js\" data-root=\"{up}\"></script>"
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
    search_index.append([pid, title])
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
        title, f"Fishtown, Philadelphia, PA {esc((p.get('zip_code') or '19125')[:5])}",
        badges([
            ("bad" if open_v else "good", f"{open_v} open violation{'s' if open_v != 1 else ''}" if open_v else "No open violations"),
            ("good", "Active rental license") if active_rental else (("warn", "Rental license inactive") if rentals else ("neutral", "")),
            ("neutral", f"Built {p['year_built']}" if p["year_built"] and p["year_built"] != "0" else ""),
            ("neutral", f"{len(biz)} food business{'es' if len(biz) != 1 else ''}" if biz else ""),
        ]),
        crumb="<a href=\"../index.html\">Fishtown</a> <span>/</span> Property",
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
        + f"<section><h2>Details</h2>{facts_html}</section>"
        + f"<section><h2>Rental license</h2>{rental_html}</section>"
        + biz_html
        + violations_section(vs, 1)
        + permits_section(ps)
        + requests_section(rs)
        + official_links(p["location"])
    )
    write(f"p/{pid}.html", page(title, body, 1, top=top, description=f"{title}, Fishtown, Philadelphia: assessed value, sale history, code violations, building permits, rental license and 311 requests."))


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
    maps_q = urllib.parse.quote(f"{name if not name.startswith('Food business at') else ''} {l['address']} Philadelphia PA 19125".strip())
    licensed_as = ""
    legal = re.sub(r'\s*\([^()]*\)\s*$', '', l['business_name'] or '')
    if l.get("legalentitytype") != "Individual" and not name.startswith("Food business at") and not looks_like_person(legal):
        licensed_as = f"<p>Licensed as {esc(title_case(legal))}.</p>"
    kind = "Restaurant, 30+ seats" if "30+" in l["licensetype"] else ("Restaurant" if l["licensetype"] == "Food Preparing and Serving" else l["licensetype"])
    has_cafe = any(is_active(c) for c in cafe)
    top = hero(
        kind, name, f"{esc(addr)}, Fishtown, Philadelphia",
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
    write(f"r/{l['licensenum']}.html", page(name, body, 1, top=top, description=f"{name} at {addr}, Fishtown, Philadelphia: license history, health inspection lookup, past businesses at this address, code violations and 311 requests."))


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
        f"<span class=\"card-addr\">{esc(title_case(l['address']))}</span></a>"
        for l in ls
    ) + "</div>"


def rest_li(ls):
    return "".join(
        f"<li data-name=\"{esc(display_name(l).lower())}\"><a href=\"{rest_url(l['licensenum'], 1)}\">{esc(display_name(l))}</a>"
        f"<span class=\"muted\"> {esc(title_case(l['address']))}</span></li>"
        for l in ls
    )


rest_top = hero(
    "Eat and drink", "Fishtown restaurants",
    "Every food license the city has on file for ZIP 19125, with openings and closures tracked from license dates.",
)
body = (
    "<div class=\"stats lift\">"
    + stat("Active food businesses", f"{len(active)}")
    + stat("New in last 12 months", f"{len(new_12)}", tone="fresh")
    + stat("Went inactive, last 12 months", f"{len(gone_12)}", "Closure or lapsed renewal")
    + "</div>"
    + "<section><p class=\"eyebrow dark\">Just opened</p><h2>New in the last 12 months</h2>" + rest_cards(new_12, "initialissuedate", "Opened", "new") + "</section>"
    + "<section><p class=\"eyebrow dark\">Recently closed</p><h2>Licenses that went inactive</h2><p class=\"muted\">An inactive license can mean a closure or a lapsed renewal.</p>" + rest_cards(gone_12, "inactivedate", "Inactive", "gone") + "</section>"
    + "<section><p class=\"eyebrow dark\">Directory</p><h2>All active food businesses</h2><input id=\"rest-filter\" class=\"search\" placeholder=\"Filter by name\" aria-label=\"Filter restaurants by name\">"
    + f"<ul class=\"cols\" id=\"rest-list\">{rest_li(active)}</ul></section>"
    + f"<section><h2>Schools and institutions with food licenses <span class=\"count\">{len(inst)}</span></h2><ul class=\"cols\">{rest_li(inst)}</ul></section>"
)
write("restaurants/index.html", page("Restaurants", body, 1, top=rest_top, description="Fishtown, Philadelphia restaurants: new openings, closures, licenses, health inspection lookups and violations."))


# ---------- neighborhood overview ----------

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


def link_or_text(pid, text):
    return f"<a href=\"{prop_url(pid, 0)}\">{esc(text)}</a>" if pid in by_parcel else esc(text)


viol_rows = [[pretty_date(v["violationdate"]), link_or_text(v["opa_account_num"], title_case(v["address"])), esc(title_case(clean(v["violationcodetitle"])))] for v in recent_viol[:25]]
perm_rows = [[pretty_date(x["permitissuedate"]), link_or_text(x["opa_account_num"], title_case(x["address"])), esc(title_case(clean(x["typeofwork"]) or x["permitdescription"]))] for x in recent_perm[:25]]
sale_rows = [[pretty_date(t["display_date"]), link_or_text(t["opa_account_num"], prop_title(by_parcel[t["opa_account_num"]])), money(t["total_consideration"])] for t in recent_sales[:25]]

home_top = hero(
    "Fishtown, Philadelphia", "Know the block before you sign the lease",
    "Code violations, permits, assessed values, rental licenses and 311 history for every address in ZIP 19125, in one place.",
    "<div class=\"search-wrap\"><svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><circle cx=\"11\" cy=\"11\" r=\"7\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/><path d=\"M20 20l-4-4\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linecap=\"round\"/></svg>"
    "<input id=\"addr-search\" class=\"search big\" placeholder=\"Search an address, e.g. 1500 Frankford Ave\" autocomplete=\"off\" aria-label=\"Search an address\">"
    "<ul id=\"addr-results\" class=\"results\"></ul></div>"
    "<div class=\"chips\"><span>Try</span>"
    "<button class=\"chip\" data-q=\"frankford ave\">Frankford Ave</button>"
    "<button class=\"chip\" data-q=\"e girard ave\">Girard Ave</button>"
    "<button class=\"chip\" data-q=\"e columbia ave\">Columbia Ave</button>"
    "<button class=\"chip\" data-q=\"shackamaxon\">Shackamaxon St</button></div>",
)
body = (
    "<div class=\"stats lift\">"
    + stat("Properties", f"{len(props):,}")
    + stat("Open code violations", f"{len(open_viol):,}", tone="alert")
    + stat("311 requests, last 30 days", f"{len(req_30):,}")
    + stat("Active food businesses", f"{len(active)}")
    + "</div>"
    + "<div class=\"grid-2\">"
    + (f"<section><p class=\"eyebrow dark\">Home values</p><h2>Median assessed value, single-family homes</h2>{sparkline(median_trend)}</section>" if median_trend else "")
    + f"<section><p class=\"eyebrow dark\">What neighbors report</p><h2>Top 311 requests, last 12 months</h2>{bars(top_req)}</section>"
    + "</div>"
    + "<section class=\"promo\"><div><p class=\"eyebrow dark\">Eat and drink</p><h2>"
    + f"{len(new_12)} new restaurants and food spots opened this year</h2><p class=\"muted\">See what opened, what closed and what used to be at every address.</p></div>"
    + "<a class=\"btn\" href=\"restaurants/index.html\">Browse restaurants</a></section>"
    + "<section><h2>Most recent recorded sales</h2><p class=\"muted\">From Department of Records deed filings, which usually run a few weeks to two months behind the actual sale.</p>" + table(["Date", "Address", "Price"], sale_rows, "No recorded sales in the last year.") + "</section>"
    + "<section><h2>New code violations, last 30 days</h2>" + table(["Date", "Address", "Violation"], viol_rows) + "</section>"
    + "<section><h2>New building permits, last 30 days</h2>" + table(["Date", "Address", "Work"], perm_rows) + "</section>"
)

# ---------- about ----------

about_top = hero("About", "Where this data comes from")
about = (
    "<section class=\"prose\">"
    "<p>Every page is built from public City of Philadelphia datasets published through OpenDataPhilly, refreshed automatically. "
    "Coverage is ZIP code 19125, which includes Fishtown, East Kensington and part of Port Richmond.</p>"
    "<ul>"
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

write("index.html", page("Fishtown, Philadelphia property and restaurant records", body, 0, top=home_top, description=
                         "Look up any Fishtown, Philadelphia address: code violations, building permits, assessed values, rental licenses, 311 requests and restaurant openings."))
write("about.html", page("About the data", about, 0, top=about_top))
write("search.json", json.dumps(search_index, separators=(",", ":")))
asset_src = os.path.join(ROOT, "assets")
shutil.copytree(asset_src, os.path.join(SITE, "assets"), dirs_exist_ok=True)
write(".nojekyll", "")

print(f"Built {len(props):,} property pages, {len(food):,} restaurant pages into site/")
