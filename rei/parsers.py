"""Turn listing-card HTML into normalised listing dicts.

Seller names/phones are deliberately NOT collected (privacy, no analytical value).
"""
import re
from bs4 import BeautifulSoup
from .units import parse_price, parse_area_sqft, AANA_SQFT

GG_BASE = "https://www.gharghaderi.com"
GG_TYPES = {"house": "house", "land": "land", "apartment": "apartment",
            "flat": "apartment", "plotting": "land"}   # plotting = land project


def _finish(rec):
    """Derive total price and price per sq ft from price basis + area."""
    price, basis, area = rec.get("price_raw_value"), rec.get("price_basis"), rec.get("area_sqft")
    if rec.get("listing_type") == "rent" and price is not None:
        basis = rec["price_basis"] = "per_month"
    total = None
    if price is not None:
        if basis == "per_aana":
            total = price * area / AANA_SQFT if area else None
        else:
            total = price
    rec["price_npr"] = total
    rec["price_per_sqft"] = (total / area) if (total and area and basis != "per_month") else None
    return rec


def split_location(raw):
    """'Pasikot  Budhanilkantha, Kathmandu' -> (neighborhood, municipality, district).
    Best effort: the site mixes ward numbers and municipality names."""
    if not raw:
        return None, None, None
    raw = re.sub(r"\.\s*$", "", raw.strip())
    district = raw.rsplit(",", 1)[-1].strip() if "," in raw else None
    head = raw.rsplit(",", 1)[0].strip() if "," in raw else raw
    neighborhood, municipality = head, None
    if re.search(r"\s{2,}", head):
        neighborhood, municipality = re.split(r"\s{2,}", head, maxsplit=1)
    else:
        m = re.match(r"^(.*?)\s+\d+\s+(.+)$", head)
        if m:
            neighborhood, municipality = m.group(1), m.group(2)
    neighborhood = neighborhood.split(",")[0].strip().title()      # drop a repeated ", Kathmandu"
    return neighborhood, (municipality or "").strip().title() or None, district


def parse_gharghaderi_cards(html):
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        d = a.find("div", class_="grid-item")
        if not d:
            continue
        m = re.match(r"^/(\w+)/(\d+)-", a["href"])
        if not m or m.group(2) in seen:
            continue
        if m.group(1) == "plotting":
            continue
        seen.add(m.group(2))
        ptype = GG_TYPES.get(m.group(1), m.group(1))
        txt = lambda cls, tag="div": (d.find(tag, class_=cls).get_text(" ", strip=True)
                                      if d.find(tag, class_=cls) else "")
        land_p = d.find("p", class_="land")
        land_txt = land_p.get_text(" ", strip=True) if land_p else ""
        spans = land_p.find_all("span") if land_p else []
        area_txt = spans[0].get_text(strip=True) if spans else ""
        beds = re.search(r"(\d+)\+?\s*Beds", land_txt)
        # road width is the number right before the word "Road"; strip the area span
        road_rest = land_txt.replace(area_txt, "", 1) if area_txt else land_txt
        road = re.search(r"(\d+(?:\.\d+)?)\s*(?:ft)?\s*Road", road_rest, re.I)
        title_price = txt("title")
        price, basis = parse_price(title_price)
        loc_raw = txt("road", "p")
        nb, muni, dist = split_location(loc_raw)
        rec = dict(
            source="gharghaderi", source_id=m.group(2), url=GG_BASE + a["href"],
            title=(d.find("img") or {}).get("alt", ""),
            listing_type=txt("loc"),                      # sale / rent
            property_type=ptype,
            price_text=title_price, price_raw_value=price, price_basis=basis,
            area_text=area_txt, area_sqft=parse_area_sqft(area_txt),
            bedrooms=int(beds.group(1)) if beds else None, bathrooms=None,
            road_ft=float(road.group(1)) if road else None,
            location_raw=loc_raw, neighborhood=nb, municipality=muni, district=dist,
            featured=bool(txt("featured")), sold=bool(txt("sold")),
        )
        out.append(_finish(rec))
    return out


def _slug_type(title):
    t = title.lower()
    for k in ("apartment", "house", "land", "flat", "commercial", "office"):
        if t.startswith(k):
            return "apartment" if k == "flat" else k
    return None


def parse_99aana_cards(html):
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for it in soup.find_all("div", class_="listing-item"):
        link = it.find("a", href=re.compile(r"/property/"))
        if not link or link["href"] in seen:        # carousel renders cards twice
            continue
        seen.add(link["href"])
        slug = link["href"].rstrip("/").rsplit("/", 1)[-1]
        title = it.get("data-title", "")
        price_txt = (it.find("span", class_="listing-price") or it).get_text(" ", strip=True)
        price, basis = parse_price(price_txt)
        area_li = it.select_one("li.main-detail-_area span")
        area_txt = area_li.get_text(strip=True) if area_li else ""   # label says 'sq m' but it is ropani-aana-paisa-daam
        li_text = " | ".join(li.get_text(" ", strip=True) for li in it.select("ul.listing-details li"))
        beds = re.search(r"Bedrooms?\s+(\d+)", li_text)
        baths = re.search(r"Bathrooms?\s+(\d+)", li_text)
        badges = [b.get_text(strip=True).lower() for b in it.select(".listing-badges span")]
        addr = it.get("data-friendly-address", "")
        parts = [p.strip() for p in addr.split(",")]
        age = it.select_one(".listing-footer span")
        rec = dict(
            source="99aana", source_id=slug, url=link["href"], title=title,
            listing_type="rent" if any("rent" in b for b in badges) else "sale",
            property_type=_slug_type(title),
            price_text=price_txt, price_raw_value=price, price_basis=basis,
            area_text=area_txt, area_sqft=parse_area_sqft(area_txt),
            bedrooms=int(beds.group(1)) if beds else None,
            bathrooms=int(baths.group(1)) if baths else None, road_ft=None,
            location_raw=addr, neighborhood=parts[0] if parts else None,
            municipality=None, district=parts[-1] if len(parts) > 1 else None,
            featured="featured" in badges, sold=False,
            posted_text=age.get_text(" ", strip=True) if age else None,
        )
        out.append(_finish(rec))
    return out