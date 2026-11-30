"""SQLite storage. A new price_history row is written only when the price changes."""
import sqlite3
from datetime import datetime, timezone

from .parsers import _finish

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT, title TEXT,
    listing_type TEXT,            -- sale / rent
    property_type TEXT,           -- house / land / apartment ...
    price_text TEXT, price_raw_value REAL, price_basis TEXT,
    price_npr REAL,               -- total price (per-aana rates x area); monthly rent for rentals
    area_text TEXT, area_sqft REAL, price_per_sqft REAL,
    bedrooms INTEGER, bathrooms INTEGER, floors REAL, road_ft REAL,
    built_year_bs INTEGER, built_year_ce INTEGER, built_up_sqft REAL,
    direction TEXT, amenities TEXT,
    location_raw TEXT, neighborhood TEXT, municipality TEXT, district TEXT, ward INTEGER,
    address_detail TEXT,
    listed_date TEXT, views INTEGER,
    area_unit_assumed INTEGER DEFAULT 0,
    featured INTEGER DEFAULT 0, sold INTEGER DEFAULT 0,
    detail_fetched INTEGER DEFAULT 0, detail_fetched_at TEXT,
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    UNIQUE (source, source_id)
);
CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    price_npr REAL, price_per_sqft REAL, price_basis TEXT,
    price_raw_value REAL,         -- the number the seller typed (per-aana rate or total)
    seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hist_listing ON price_history(listing_id, seen_at);
"""

# Columns written from list-page cards on every run.
CARD_COLS = ["url", "title", "listing_type", "property_type", "price_text", "price_raw_value",
             "price_basis", "price_npr", "area_text", "area_sqft", "price_per_sqft", "bedrooms",
             "bathrooms", "road_ft", "location_raw", "neighborhood", "municipality", "district",
             "featured", "sold"]
# For these, a card with no value must not erase what a detail page already filled in.
KEEP_IF_NULL = {"bedrooms", "bathrooms", "road_ft", "municipality", "district",
                "area_text", "area_sqft", "price_per_sqft"}
# Once a detail page has been read, its (more exact) area drives these derived columns.
DETAIL_OWNED = ("area_text", "area_sqft", "price_per_sqft", "price_npr")


def connect(path="data/listings.db"):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(price_history)")}
    if "price_raw_value" not in cols:                      # older database: add the column
        con.execute("ALTER TABLE price_history ADD COLUMN price_raw_value REAL")
        con.commit()
    return con


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def upsert_listing(con, rec, now=None):
    """Insert/update one listing from a list card. Returns 'new', 'price_changed' or 'unchanged'."""
    now = now or _now()
    row = con.execute("SELECT id, price_npr, price_raw_value, detail_fetched FROM listings "
                      "WHERE source=? AND source_id=?", (rec["source"], rec["source_id"])).fetchone()
    vals = {c: rec.get(c) for c in CARD_COLS}
    vals["featured"], vals["sold"] = int(bool(vals["featured"])), int(bool(vals["sold"]))
    if row is None:
        cur = con.execute(
            f"INSERT INTO listings (source, source_id, {', '.join(CARD_COLS)}, first_seen, last_seen) "
            f"VALUES (?, ?, {', '.join('?' for _ in CARD_COLS)}, ?, ?)",
            (rec["source"], rec["source_id"], *vals.values(), now, now))
        _history(con, cur.lastrowid, vals, now)
        return "new"

    changed = (vals["price_raw_value"] is not None and vals["price_raw_value"] != row["price_raw_value"])
    if row["detail_fetched"]:
        if changed:   # seller changed the price: re-derive the total using the detail-page area
            cur_area = con.execute("SELECT area_sqft FROM listings WHERE id=?", (row["id"],)).fetchone()[0]
            derived = _finish(dict(listing_type=vals["listing_type"], price_raw_value=vals["price_raw_value"],
                                   price_basis=vals["price_basis"], area_sqft=cur_area))
            vals["price_npr"], vals["price_per_sqft"] = derived["price_npr"], derived["price_per_sqft"]
            for c in ("area_text", "area_sqft"):
                vals.pop(c)
        else:
            for c in DETAIL_OWNED:
                vals.pop(c)
    sets = ", ".join(f"{c}=COALESCE(?, {c})" if c in KEEP_IF_NULL else f"{c}=?" for c in vals)
    con.execute(f"UPDATE listings SET {sets}, last_seen=?, is_active=1 WHERE id=?",
                (*vals.values(), now, row["id"]))
    if changed:
        _history(con, row["id"], vals, now)
        return "price_changed"
    return "unchanged"


def _history(con, listing_id, vals, now):
    if vals.get("price_npr") is None:
        return
    con.execute("INSERT INTO price_history (listing_id, price_npr, price_per_sqft, price_basis, price_raw_value, seen_at) "
                "VALUES (?,?,?,?,?,?)",
                (listing_id, vals["price_npr"], vals.get("price_per_sqft"), vals.get("price_basis"),
                 vals.get("price_raw_value"), now))


def _rederive_history(con, listing_id, listing_type, basis, area, current_raw):
    """The area was corrected: recompute the totals of this listing's history rows from the price the
    seller typed. This is a correction of OUR numbers, not a price change, so no new row is added."""
    rows = con.execute("SELECT id, price_raw_value FROM price_history WHERE listing_id=?", (listing_id,)).fetchall()
    for h in rows:
        raw = h["price_raw_value"] if h["price_raw_value"] is not None else current_raw
        if raw is None:
            continue
        rec = _finish(dict(listing_type=listing_type, price_raw_value=raw, price_basis=basis, area_sqft=area))
        con.execute("UPDATE price_history SET price_npr=?, price_per_sqft=?, price_raw_value=? WHERE id=?",
                    (rec["price_npr"], rec["price_per_sqft"], raw, h["id"]))


def update_detail(con, source, source_id, d, now=None):
    """Merge detail-page fields into a listing and recompute the area-derived columns.

    Area rule: apartments/flats are priced on built-up area when the page gives it
    (their 'land area' is the plot, not the flat); everything else uses land area.
    """
    now = now or _now()
    row = con.execute("SELECT * FROM listings WHERE source=? AND source_id=?", (source, source_id)).fetchone()
    if row is None:
        return None
    if row["property_type"] == "apartment" and d.get("built_up_sqft"):
        area = d["built_up_sqft"]
    else:
        area = d.get("detail_area_sqft") or row["area_sqft"]
    rec = _finish(dict(listing_type=row["listing_type"], price_raw_value=row["price_raw_value"],
                       price_basis=row["price_basis"], area_sqft=area))
    keep = lambda new, old: new if new is not None else old
    con.execute("""UPDATE listings SET
        area_sqft=?, price_npr=?, price_per_sqft=?, area_unit_assumed=?,
        bedrooms=?, bathrooms=?, floors=?, road_ft=?, built_year_bs=?, built_year_ce=?,
        built_up_sqft=?, direction=?, amenities=?, municipality=?, district=?, ward=?,
        address_detail=?, listed_date=?, views=?,
        detail_fetched=1, detail_fetched_at=?, last_seen=?
        WHERE id=?""",
        (area, rec["price_npr"], rec["price_per_sqft"], int(bool(d.get("area_unit_assumed"))),
         keep(d.get("bedrooms"), row["bedrooms"]), keep(d.get("bathrooms"), row["bathrooms"]),
         d.get("floors"), keep(d.get("road_ft"), row["road_ft"]),
         d.get("built_year_bs"), d.get("built_year_ce"), d.get("built_up_sqft"),
         d.get("direction"), d.get("amenities"),
         keep(d.get("municipality"), row["municipality"]), keep(d.get("district"), row["district"]),
         d.get("ward"), d.get("address_detail"), d.get("listed_date"), d.get("views"),
         now, now, row["id"]))
    if rec["price_npr"] is not None and rec["price_npr"] != row["price_npr"]:
        _rederive_history(con, row["id"], row["listing_type"], row["price_basis"], area, row["price_raw_value"])
    return rec["price_npr"]


def pending_details(con, source, limit=None, only_assumed=False):
    """Listings still waiting for a detail page. only_assumed=True: just the re-queued ones
    (area came from a bare number), e.g. after the area rules changed."""
    q = ("SELECT source_id, url, property_type FROM listings "
         "WHERE source=? AND detail_fetched=0 AND is_active=1")
    if only_assumed:
        q += " AND area_unit_assumed=1"
    q += " ORDER BY area_unit_assumed DESC, first_seen DESC, id DESC"       # re-queued rows first
    if limit:
        q += f" LIMIT {int(limit)}"
    return con.execute(q, (source,)).fetchall()


def requeue_assumed(con, source):
    """Mark listings whose area was a bare number as needing a fresh detail fetch."""
    n = con.execute("UPDATE listings SET detail_fetched=0 WHERE source=? AND area_unit_assumed=1",
                    (source,)).rowcount
    con.commit()
    return n


def mark_inactive(con, source, run_started_at):
    """Listings of a source not seen in this run are probably removed/sold."""
    con.execute("UPDATE listings SET is_active=0 WHERE source=? AND last_seen < ?",
                (source, run_started_at))
