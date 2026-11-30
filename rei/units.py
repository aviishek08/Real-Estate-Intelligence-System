"""Normalise Nepali prices and land-area units into plain numbers."""
import re

# Square feet per unit. Hill/Kathmandu system (ropani) and Terai system (bigha).
SQFT = {
    "ropani": 5476.0,
    "aana": 342.25, "anna": 342.25, "ana": 342.25,
    "paisa": 85.5625,
    "daam": 21.390625, "dam": 21.390625,
    "dhur": 182.25,
    "kattha": 3645.0, "katha": 3645.0,
    "bigha": 72900.0,
    "sqft": 1.0,
    "sqm": 10.7639,
}
AANA_SQFT = SQFT["aana"]

_MULT = {"crore": 1e7, "lakh": 1e5, "lac": 1e5, "thousand": 1e3, "hajar": 1e3}


def parse_price(text):
    """Return (amount_npr, basis); basis in {'total','per_aana','per_month',None}.

    Handles 'रु. 7 Crore 85 Lakh', 'Rs.35,000,000', 'Rs. 18 Lakh per aana',
    'Rs. 70000/ per month'. 'Negotiable' or junk -> (None, None).
    A stray number after crore/lakh words (e.g. '3 Crore 10 Lakh 1') is a
    data-entry typo and is ignored.
    """
    if not text:
        return None, None
    t = text.lower().replace("रु.", " ").replace("rs.", " ").replace("rs", " ")
    if re.search(r"\bto\b", t):                      # range -> midpoint
        halves = [parse_price(h + (" per aana" if "per aana" in t else ""))[0]
                  for h in re.split(r"\bto\b", t, maxsplit=1)]
        halves = [h for h in halves if h]
        if len(halves) == 2:
            basis = "per_aana" if "per aana" in t else ("per_month" if "month" in t else "total")
            return sum(halves) / 2, basis
    basis = "total"
    if "per aana" in t or "per anna" in t or "/aana" in t:
        basis = "per_aana"
    elif "month" in t:
        basis = "per_month"

    parts = re.findall(r"(\d[\d,]*\.?\d*)\s*(crore|lakh|lac|thousand|hajar)?", t)
    total, used_unit = 0.0, False
    for num, unit in parts:
        if unit:
            total += float(num.replace(",", "")) * _MULT[unit]
            used_unit = True
    if used_unit:
        return total, basis
    nums = [float(n.replace(",", "")) for n, _ in parts if n.strip(",")]
    if not nums or nums[0] < 1000:      # '81 2025'-style junk
        return None, None
    return nums[0], basis


_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(ropani|a+n+a+|paisa|daam|dam|dhur|kattha|katha|bigha|sq\.?\s?ft|sqft|sq\.?\s?m)\b",
    re.I,
)
_DASH_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\s*$")


def _parse_area_segment(text):
    """One area expression (no commas / alternates): ranges, ropani-aana-paisa-daam, unit words."""
    if not text:
        return None
    parts = re.split(r"\s+to\s+|(?<=[a-z])\s*-\s*(?=\d)", text.strip(), flags=re.I)
    if len(parts) == 2:                          # range -> midpoint
        lo, hi = _parse_area_segment(parts[0]), _parse_area_segment(parts[1])
        if lo and hi:
            return (lo + hi) / 2
    first = text.strip()
    m = _DASH_RE.match(first)
    if m:
        r, a, p, d = (float(x) for x in m.groups())
        return r * SQFT["ropani"] + a * SQFT["aana"] + p * SQFT["paisa"] + d * SQFT["daam"]
    total, found = 0.0, False
    for num, unit in _UNIT_RE.findall(first):
        u = re.sub(r"[\s.]", "", unit.lower())
        if re.fullmatch(r"a+n+a+", u):          # aana, anna, anaa, aanaa ... all spellings
            u = "aana"
        if u not in SQFT:
            continue
        total += float(num) * SQFT[u]
        found = True
    return total if found else None


def parse_area_sqft(text):
    """'3 aana 3 paisa', '0-4-1-3' (ropani-aana-paisa-daam), '1100 sqft',
    '7 bigha 15 kattha' -> square feet. None if no unit is present (a bare
    number is usually road width, not area).

    Sellers' quirks handled here:
      - '6 .1 aana'                      -> stray space in a decimal -> 6.1 aana
      - '5 Ropani 11 Aana / 31145 sqft'  -> same area written twice: use the first form, never add both
      - '0-4-1-3, 0-4-1-3, 0-3-1-3'      -> several plots: first plot only
    """
    if not text:
        return None
    text = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", text)
    head = text.split(",")[0]                                  # multi-plot listings: first plot
    for seg in re.split(r"\s*(?:/|=|\()\s*", head):          # alternate spellings of one area
        v = _parse_area_segment(seg)
        if v is not None:
            return v
    return None
