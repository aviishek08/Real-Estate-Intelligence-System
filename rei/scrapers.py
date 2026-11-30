"""Pagination loops for each site. Parsing lives in parsers.py."""
from . import db
from .detail import parse_gharghaderi_detail, parse_99aana_detail
from .parsers import parse_gharghaderi_cards, parse_99aana_cards

GG = "https://www.gharghaderi.com"
GG_CATEGORIES = (
    [f"{GG}/house-for-sale/{d}/" for d in ("kathmandu", "lalitpur", "bhaktapur")]
    + [f"{GG}/land-for-sale/{d}/" for d in ("kathmandu", "lalitpur", "bhaktapur")]
    + [f"{GG}/apartments-for-sale/{d}/" for d in ("kathmandu", "lalitpur")]
)

# Sale listings: 3,042 listings, 10 per page, 305 pages (read from the Buy page's pager).
AANA_BUY = "https://99aana.com/buy-sell-or-rent-land-house-flat-or-any-real-estate-in-nepal/"
AANA_MAX_PAGES = 305


def _crawl(fetcher, url_for_page, parser, max_pages, state=None):
    """Yield listings page by page; stop on an empty page or a page with no new IDs.

    state["complete"] is set False when a crawl did NOT reach the natural end of the listing
    (page limit hit, or a page failed to load). Only complete crawls may mark missing listings inactive.
    """
    seen, natural_end = set(), False
    for n in range(1, max_pages + 1):
        html = fetcher.get(url_for_page(n))
        if not html:
            break                                   # failed / blocked / 404: we cannot call this complete
        cards = parser(html)
        new = [c for c in cards if c["source_id"] not in seen]
        if not new:
            natural_end = True                      # a page that loaded fine but has nothing new
            break
        seen.update(c["source_id"] for c in new)
        print(f"  page {n}: {len(new)} listings")
        yield from new
    if state is not None and not natural_end:
        state["complete"] = False


def scrape_gharghaderi(fetcher, max_pages=30, state=None):
    for base in GG_CATEGORIES:
        print(f"[gharghaderi] {base}")
        yield from _crawl(fetcher,
                          lambda n, b=base: b if n == 1 else f"{b}?page={n}",
                          parse_gharghaderi_cards, max_pages, state)


def scrape_99aana(fetcher, max_pages=AANA_MAX_PAGES, state=None):
    print("[99aana] buy (sale) listing pages")
    yield from _crawl(fetcher,
                      lambda n: AANA_BUY if n == 1 else f"{AANA_BUY}page/{n}/",
                      parse_99aana_cards, max_pages, state)


KEY_DETAIL_FIELDS = ("bedrooms", "bathrooms", "detail_area_sqft", "listed_date", "floors", "views")

DETAIL_PARSERS = {
    "gharghaderi": lambda html, ptype: parse_gharghaderi_detail(html, ptype),
    "99aana": lambda html, ptype: parse_99aana_detail(html),
}


def enrich_details(con, fetcher, source, limit=100, only_assumed=False):
    """Fetch detail pages for listings that don't have one yet (re-queued rows first, then newest).
    Prints progress every 10 pages and a final summary. Returns (done, failed)."""
    todo = db.pending_details(con, source, limit, only_assumed)
    total = len(todo)
    print(f"[{source}] fetching {total} detail pages (about {total * fetcher.delay / 60:.1f} min)")
    done = failed = 0
    for i, row in enumerate(todo, 1):
        html = fetcher.get(row["url"])
        if not html:
            failed += 1
            print(f"  [{i}/{total}] no page returned for {row['url']}")
            continue
        try:
            detail = DETAIL_PARSERS[source](html, row["property_type"])
            if not any(detail.get(k) is not None for k in KEY_DETAIL_FIELDS):
                failed += 1                  # e.g. a block/challenge page or a changed layout: keep it queued
                print(f"  [{i}/{total}] no listing data found in {row['url']} (blocked or layout changed?)")
                continue
            db.update_detail(con, source, row["source_id"], detail)
            done += 1
        except Exception as e:                       # one bad page must not stop the run
            failed += 1
            print(f"  [{i}/{total}] could not parse {row['url']}: {e}")
        if i % 10 == 0:
            con.commit()
            print(f"  detail pages: {i}/{total} done ({done} saved, {failed} failed)")
    con.commit()
    print(f"[{source}] detail pages finished: {done} saved, {failed} failed, "
          f"{len(db.pending_details(con, source, only_assumed=only_assumed))} still waiting")
    return done, failed
