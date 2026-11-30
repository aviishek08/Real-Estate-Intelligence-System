"""Run once: python repair_price_history.py

Earlier versions recorded parsing corrections (e.g. an area fixed from 9.5 sq ft to 9.5 aana) as if the
seller had changed the price. This collapses any listing whose history rows are less than a day apart
into a single current row, and fills in the price the seller typed.
"""
import sqlite3
from datetime import datetime

from rei import db

con = db.connect("data/listings.db")
fixed = 0
for lst in con.execute("SELECT id, price_npr, price_per_sqft, price_basis, price_raw_value FROM listings").fetchall():
    rows = con.execute("SELECT id, seen_at FROM price_history WHERE listing_id=? ORDER BY seen_at, id",
                       (lst["id"],)).fetchall()
    if len(rows) < 2:
        continue
    span = datetime.fromisoformat(rows[-1]["seen_at"]) - datetime.fromisoformat(rows[0]["seen_at"])
    if span.days >= 1:
        continue                                   # genuinely spread over days: leave for review
    keep = rows[-1]["id"]
    con.execute("DELETE FROM price_history WHERE listing_id=? AND id<>?", (lst["id"], keep))
    con.execute("UPDATE price_history SET price_npr=?, price_per_sqft=?, price_basis=?, price_raw_value=? WHERE id=?",
                (lst["price_npr"], lst["price_per_sqft"], lst["price_basis"], lst["price_raw_value"], keep))
    fixed += 1
# any remaining single-row history with no typed price: take it from the listing
con.execute("""UPDATE price_history SET price_raw_value =
               (SELECT price_raw_value FROM listings WHERE listings.id = price_history.listing_id)
               WHERE price_raw_value IS NULL""")
con.commit()
con.close()
print(f"Collapsed {fixed} listings whose 'price change' happened within one day (parsing corrections).")
