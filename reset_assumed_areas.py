"""Run once: python reset_assumed_areas.py

Re-queues listings whose detail-page area was a bare number (no unit), so the next
`run_scrape.py --details N` re-reads them with the corrected rule (small numbers = aana).
"""
import sqlite3

con = sqlite3.connect("data/listings.db")
n = con.execute("UPDATE listings SET detail_fetched=0 WHERE area_unit_assumed=1").rowcount
con.commit()
print(f"{n} listings queued for a fresh detail fetch")
