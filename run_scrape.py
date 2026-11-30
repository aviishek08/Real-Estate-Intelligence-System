"""Run: python run_scrape.py [--sites gharghaderi 99aana] [--max-pages 30] [--details 100] [--delay 2]"""
import argparse
from datetime import datetime, timezone

from rei import db
from rei.fetch import PoliteFetcher
from rei.scrapers import scrape_gharghaderi, scrape_99aana, enrich_details

SITES = {"gharghaderi": scrape_gharghaderi, "99aana": scrape_99aana}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", nargs="+", default=list(SITES), choices=list(SITES))
    ap.add_argument("--max-pages", type=int, default=None, help="default: 30 for gharghaderi, 305 (all) for 99aana")
    ap.add_argument("--details", type=int, default=0, metavar="N",
                    help="also fetch detail pages for up to N listings per site that have none yet")
    ap.add_argument("--redo-assumed", action="store_true",
                    help="skip the crawl; re-read the detail pages of listings whose area was a bare number")
    ap.add_argument("--delay", type=float, default=2.0)
    ap.add_argument("--db", default="data/listings.db")
    args = ap.parse_args()

    con = db.connect(args.db)
    fetcher = PoliteFetcher(delay=args.delay)
    if args.redo_assumed:
        for site in args.sites:
            n = db.requeue_assumed(con, site)
            print(f"[{site}] {n} listings with an assumed area queued for a fresh detail fetch")
            if n:
                enrich_details(con, fetcher, site, limit=n, only_assumed=True)
        con.close()
        return
    for site in args.sites:
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        counts = {"new": 0, "price_changed": 0, "unchanged": 0}
        state = {"complete": True}
        kw = {"max_pages": args.max_pages} if args.max_pages else {}
        for rec in SITES[site](fetcher, state=state, **kw):
            counts[db.upsert_listing(con, rec)] += 1
        con.commit()
        if sum(counts.values()) and state["complete"]:
            db.mark_inactive(con, site, started)         # safe: we saw every listing that still exists
            con.commit()
        elif sum(counts.values()):
            print(f"[{site}] partial crawl (page limit reached or a page failed): "
                  f"listings not seen this run are left as they are")
        print(f"[{site}] done: {counts}")
        if args.details:
            enrich_details(con, fetcher, site, limit=args.details)
    con.close()


if __name__ == "__main__":
    main()
