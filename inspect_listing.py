"""Run: python inspect_listing.py 7346   -- prints everything stored for one listing (by source_id)."""
import sqlite3
import sys

sid = sys.argv[1] if len(sys.argv) > 1 else input("source_id: ")
con = sqlite3.connect("data/listings.db")
con.row_factory = sqlite3.Row
rows = con.execute("SELECT * FROM listings WHERE source_id=?", (sid,)).fetchall()
if not rows:
    print("no listing with that id")
for r in rows:
    print("-" * 60)
    for k in r.keys():
        print(f"{k:20} {r[k]}")
    hist = con.execute("SELECT seen_at, price_npr FROM price_history WHERE listing_id=? ORDER BY seen_at", (r["id"],)).fetchall()
    print("price history:", [tuple(h) for h in hist])
