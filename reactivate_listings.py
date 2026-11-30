"""Run once: python reactivate_listings.py

An earlier version marked every listing it did not see in a page-limited crawl as inactive.
This switches them all back on. From now on only a COMPLETE crawl (one that reaches the end of
every category) can mark a listing inactive.
"""
import sqlite3

con = sqlite3.connect("data/listings.db")
before = con.execute("SELECT COUNT(*) FROM listings WHERE is_active=0").fetchone()[0]
con.execute("UPDATE listings SET is_active=1")
con.commit()
total = con.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
print(f"Reactivated {before} listings. {total} listings are now active.")
