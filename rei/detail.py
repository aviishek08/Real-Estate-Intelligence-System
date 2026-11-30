"""Parse listing detail pages. Returns only fields the list cards don't have (or have less reliably).

Owner name / phone / email are never read.
"""
import json
import re
from bs4 import BeautifulSoup

from .units import AANA_SQFT, parse_area_sqft

OWNER_KEYS = {"name", "phone", "email"}
BARE_AANA_MAX = 200     # a bare number below this is read as aana, otherwise sq ft
BS_TO_CE = 57            # Bikram Sambat year -> approx. Gregorian year (2073 BS ~ 2016 CE)


def _int(x):
    m = re.search(r"\d+", x or "")
    return int(m.group()) if m else None


def _num(x):
    m = re.search(r"\d+(?:\.\d+)?", (x or "").replace(",", ""))
    return float(m.group()) if m else None


def _area_from_detail(text):
    """'10 aana' -> sqft via units. A bare number has no unit: below 200 it is read as aana
    ('11'), otherwise as sq ft ('1069.50'). Either way it is flagged as an assumption."""
    if not text or text.strip() in {"-", ""}:
        return None, False
    a = parse_area_sqft(text)
    if a is not None:
        return a, False
    n = _num(text)
    if not n:
        return None, False
    # No unit given. Nobody lists a 11 sq ft plot, so small numbers are aana; larger ones are sq ft.
    return (n * AANA_SQFT, True) if n < BARE_AANA_MAX else (n, True)


def _clean_direction(x):
    """The site's form default 'Select Direction' means 'not given'."""
    if not x or x.strip().lower().startswith("select") or x.strip() in {"-", ""}:
        return None
    return x.strip()


def parse_gharghaderi_detail(html, property_type=None):
    soup = BeautifulSoup(html, "html.parser")
    kv = {}
    for row in soup.select("tr"):
        k, v = row.find("td", class_="test"), row.find("td", class_="test1")
        if not (k and v):
            continue
        key = re.sub(r"\s*:\s*$", "", k.get_text(" ", strip=True)).strip().lower()
        if key in OWNER_KEYS or not key:
            continue
        kv.setdefault(key, re.sub(r"\s+", " ", v.get_text(" ", strip=True)))

    area_txt = kv.get("land area") or kv.get("space area")
    area_sqft, unit_assumed = _area_from_detail(area_txt)

    spans = [s.get_text(strip=True) for s in soup.select(".author-text")]
    views = next((int(s.replace(",", "")) for s in spans if re.fullmatch(r"[\d,]+", s)), None)
    posted_ago = next((s for s in spans if "ago" in s), None)

    built_bs = _int(kv.get("built year"))
    if built_bs and not 1990 <= built_bs <= 2100:       # typo guard (BS years ~2000-2085)
        built_bs = None
    built_up = parse_area_sqft(kv.get("built up"))

    return dict(
        detail_area_text=area_txt, detail_area_sqft=area_sqft, area_unit_assumed=unit_assumed,
        bedrooms=_int(kv.get("bedroom")), bathrooms=_int(kv.get("bathroom")),
        floors=None if property_type == "apartment" else _num(kv.get("no of flat")),  # "No of Flat" = flats in an apartment building, storeys in a house
        built_year_bs=built_bs, built_year_ce=(built_bs - BS_TO_CE) if built_bs else None,
        built_up_sqft=built_up, direction=_clean_direction(kv.get("direction")),
        road_ft=_num(kv.get("road size")),
        listed_date=kv.get("date"), posted_ago=posted_ago, views=views,
        ward=_int(kv.get("ward no")), municipality=kv.get("muncipality") or None,
        district=kv.get("district") or None, tole=kv.get("tole") or None,
        amenities=None,
    )


def _ld_dates(html):
    pub = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
    mod = re.search(r'"dateModified"\s*:\s*"([^"]+)"', html)
    return (pub.group(1)[:10] if pub else None, mod.group(1)[:10] if mod else None)


_PHONE = re.compile(r"\b9[78]\d{8}\b")


def parse_99aana_detail(html):
    soup = BeautifulSoup(html, "html.parser")
    desc_el = soup.select_one(".property-description")
    desc = re.sub(r"\s+", " ", desc_el.get_text(" ", strip=True)) if desc_el else ""
    desc = _PHONE.sub("", desc)                       # never keep phone numbers
    # Only the text before "Similar Properties" belongs to this listing
    desc = desc.split("Similar Properties")[0]

    main = soup.select_one(".property-main-features")
    area_li = main.select_one("li.main-detail-_area span") if main else None
    area_txt = area_li.get_text(strip=True) if area_li else None

    pub, mod = _ld_dates(html)
    ptype = soup.select_one(".property-type-badge")
    features = [li.get_text(strip=True) for li in soup.select(".property-features li")]

    def rx(pattern, flags=re.I):
        m = re.search(pattern, desc, flags)
        return m.group(1) if m else None

    addr = rx(r"Address\s*[:\-–]\s*(.+?)(?=\s+(?:Total Land Area|Land Area|Area|Road|Contact|Number|Nearby|Facebook)\b|$)")
    out = dict(
        detail_area_text=area_txt, detail_area_sqft=parse_area_sqft(area_txt) if area_txt else None,
        area_unit_assumed=False,
        bedrooms=_int(rx(r"(\d+)\s*bed\s*rooms?")), bathrooms=_int(rx(r"(\d+)\s*bath\s*rooms?")),
        floors=_num(rx(r"(\d+(?:\.\d+)?)\s*[- ]?stor(?:e)?y?(?:ied|ey)")),
        built_year_bs=_int(rx(r"build(?:t)?\s*year\s*[:\-]?\s*(\d{4})")),
        built_year_ce=None, built_up_sqft=None,   # CE filled below
        direction=(rx(r"(?:facing|faces)\s+(?:is\s+)?(?:towards\s+)?the\s+([A-Za-z\- ]+?)\s+direction")
                   or rx(r"\b([A-Za-z]+(?:-[A-Za-z]+)?)\s+direction")),
        road_ft=_num(rx(r"(\d+(?:\.\d+)?)\s*(?:ft|feet|foot)\b")),
        listed_date=pub, posted_ago=None, views=None, modified_date=mod,
        ward=None, municipality=None, district=None, tole=None,
        amenities=", ".join(features) or None,
        property_type_detail=ptype.get_text(strip=True) if ptype else None,
        address_detail=addr,
    )
    bs = out["built_year_bs"]
    if bs and not 1990 <= bs <= 2100:
        out["built_year_bs"] = bs = None
    out["built_year_ce"] = (bs - BS_TO_CE) if bs else None
    return out
