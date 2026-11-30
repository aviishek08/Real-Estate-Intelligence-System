"""Run: python check_details.py -- shows how many listings have had their detail page read, and when."""
import sqlite3

con = sqlite3.connect("data/listings.db")
q = lambda sql: con.execute(sql).fetchall()

print("Detail pages read, by source:")
for src, total, got in q("SELECT source, COUNT(*), SUM(detail_fetched) FROM listings GROUP BY source"):
    print(f"  {src}: {got} of {total} listings have detail data")

print("\nMost recent detail fetches (time is UTC):")
for row in q("""SELECT source_id, property_type, bedrooms, bathrooms, views, detail_fetched_at
                FROM listings WHERE detail_fetched=1
                ORDER BY detail_fetched_at DESC LIMIT 8"""):
    print("  ", row)

print("\nFetches per day:")
for day, n in q("""SELECT substr(detail_fetched_at, 1, 10), COUNT(*) FROM listings
                   WHERE detail_fetched=1 GROUP BY 1 ORDER BY 1 DESC LIMIT 5"""):
    print(f"  {day}: {n}")
