from pathlib import Path
import pytest
from rei.units import parse_price, parse_area_sqft
from rei.detail import parse_gharghaderi_detail, parse_99aana_detail
from rei.parsers import parse_99aana_cards, parse_gharghaderi_cards
from rei import db

FIX = Path(__file__).parent / "fixtures"
read = lambda n: (FIX / n).read_text(encoding="utf-8", errors="ignore")


def test_ranges():
    assert parse_price("Rs.13 lakh 50 thousand to Rs. 15 lakh 50 thousand per aana") == (1_450_000, "per_aana")
    assert parse_area_sqft("3 aana-4 aana") == pytest.approx(3.5 * 342.25)
    assert parse_area_sqft("0-3-0-0 to 0-5-2-0") == pytest.approx((3 * 342.25 + 5 * 342.25 + 2 * 85.5625) / 2)


def test_gg_house_detail():
    d = parse_gharghaderi_detail(read("gg_house_detail.html"), "house")
    assert (d["bedrooms"], d["bathrooms"], d["floors"]) == (6, 4, 2.5)
    assert d["built_year_bs"] == 2073 and d["built_year_ce"] == 2016
    assert d["detail_area_sqft"] == pytest.approx(1069.5) and d["area_unit_assumed"] is True
    assert d["views"] == 6041 and d["direction"] == "South West"
    assert "9841378828" not in str(d)                      # owner phone never captured


def test_gg_land_detail():
    d = parse_gharghaderi_detail(read("gg_land_detail.html"), "land")
    assert d["detail_area_sqft"] == pytest.approx(3422.5) and d["area_unit_assumed"] is False
    assert d["road_ft"] == 20 and d["listed_date"] == "2026-11-18" and d["ward"] == 4


def test_gg_apartment_detail_uses_built_up_not_plot():
    d = parse_gharghaderi_detail(read("gg_apartment_detail.html"), "apartment")
    assert d["built_up_sqft"] == 700 and d["floors"] is None and d["bathrooms"] == 2


def test_99aana_details():
    h = parse_99aana_detail(read("99aana_house_detail.html"))
    assert (h["bedrooms"], h["bathrooms"], h["road_ft"]) == (4, 4, 13)
    assert h["listed_date"] == "2023-11-21" and h["built_year_ce"] == 2011
    assert h["amenities"] == "balcony, Internet, Parking, solar"
    assert h["address_detail"].startswith("Downtown Housing, Imadol")     # title says Mahalaxmi
    assert "9843644558" not in str(h)
    l = parse_99aana_detail(read("99aana_land_detail.html"))
    assert l["listed_date"] == "2024-02-19" and l["detail_area_sqft"] == pytest.approx(1369)


def test_99aana_cards_pick_up_beds_baths():
    recs = parse_99aana_cards(read("99aana_house_detail.html"))
    r = next(x for x in recs if x["source_id"].endswith("7021"))
    assert (r["bedrooms"], r["bathrooms"]) == (5, 3)


def test_update_detail_recomputes_price_per_sqft(tmp_path):
    con = db.connect(str(tmp_path / "t.db"))
    card = next(r for r in parse_gharghaderi_cards(read("gharghaderi_home.html")) if r["source_id"] == "8070")
    assert card["area_sqft"] is None and card["price_per_sqft"] is None      # card had no area
    db.upsert_listing(con, card)
    total = db.update_detail(con, "gharghaderi", "8070",
                             dict(detail_area_sqft=1369.0, bedrooms=3, bathrooms=2, built_up_sqft=None))
    row = con.execute("SELECT * FROM listings WHERE source_id='8070'").fetchone()
    assert row["detail_fetched"] == 1 and row["bathrooms"] == 2
    assert row["price_per_sqft"] == pytest.approx(total / 1369.0)
    # a later list-page refresh must not wipe the detail-derived area
    db.upsert_listing(con, card)
    row = con.execute("SELECT * FROM listings WHERE source_id='8070'").fetchone()
    assert row["area_sqft"] == 1369.0 and row["bathrooms"] == 2


def test_aana_spelling_variants():
    expected = 3 * 342.25 + 85.5625
    for txt in ["3 aana 1 paisa", "3anaa 1 paisa", "3 Aana 1 Paisa", "3 anna 1 paisa", "3aanaa 1 paisa"]:
        assert parse_area_sqft(txt) == pytest.approx(expected), txt


def test_location_with_embedded_district():
    from rei.parsers import split_location
    assert split_location("Purano Naikap, Kathmandu 13 Chandragiri, Kathmandu") == \
        ("Purano Naikap", "Chandragiri", "Kathmandu")
    assert split_location("PATHIBHARA HEIGHT COLONY, Kathmandu")[0] == "Pathibhara Height Colony"


def test_bare_area_numbers():
    from rei.detail import _area_from_detail
    assert _area_from_detail("11") == (pytest.approx(11 * 342.25), True)         # 11 aana, not 11 sq ft
    assert _area_from_detail("1069.50") == (pytest.approx(1069.5), True)         # large bare number = sq ft
    assert _area_from_detail("10 aana") == (pytest.approx(3422.5), False)


def test_area_quirks_from_real_listings():
    assert parse_area_sqft("6 .1 aana") == pytest.approx(6.1 * 342.25)                    # stray space in decimal
    assert parse_area_sqft("5 Ropani 11 Aana / 31145 sqft") == pytest.approx(5 * 5476 + 11 * 342.25)  # not doubled
    assert parse_area_sqft("31145 sqft / 5 ropani 11 aana") == pytest.approx(31145)


def test_partial_crawl_is_not_complete_but_full_crawl_is():
    from rei import scrapers

    def card(i):
        return dict(source="x", source_id=str(i))

    cards = {"<html>p1</html>": [card(1), card(2)], "<html>p2</html>": [card(3)], "<html>p3</html>": []}
    html_for = {1: "<html>p1</html>", 2: "<html>p2</html>", 3: "<html>p3</html>"}

    class F:                               # pages 1-2 have listings; page 3 loads fine but is empty
        def get(self, url):
            return html_for[int(url)]
    parser = lambda html: cards[html]

    full = {"complete": True}
    got = list(scrapers._crawl(F(), lambda n: str(n), parser, max_pages=10, state=full))
    assert len(got) == 3 and full["complete"] is True

    partial = {"complete": True}
    got = list(scrapers._crawl(F(), lambda n: str(n), parser, max_pages=2, state=partial))
    assert len(got) == 3 and partial["complete"] is False        # stopped by the page limit

    class Broken:
        def get(self, url):
            return None                    # blocked / failed
    failed = {"complete": True}
    list(scrapers._crawl(Broken(), lambda n: str(n), parser, max_pages=5, state=failed))
    assert failed["complete"] is False


def test_direction_placeholder_is_not_a_direction():
    from rei.detail import _clean_direction
    assert _clean_direction("Select Direction") is None
    assert _clean_direction("South West") == "South West"
    assert _clean_direction(None) is None


def test_redo_assumed_rereads_only_assumed_listings_and_fixes_area(tmp_path):
    """Reproduces listing 7346: area 9.5 stored as sq ft, then re-read with the corrected rule."""
    from rei import db, scrapers
    con = db.connect(str(tmp_path / "r.db"))
    base = dict(source="gharghaderi", url="http://x/1", title="Huge Land on sale", listing_type="sale",
                property_type="land", price_text="13 Lakh Per Aana", price_raw_value=1_300_000.0,
                price_basis="per_aana", area_text="9.5", bedrooms=None, bathrooms=None, road_ft=None,
                location_raw="", neighborhood="Tathali", municipality=None, district="Bhaktapur",
                featured=0, sold=0, price_npr=1_300_000 * 9.5 / 342.25, area_sqft=9.5, price_per_sqft=3798.39)
    db.upsert_listing(con, dict(base, source_id="7346"))
    db.upsert_listing(con, dict(base, source_id="1111", url="http://x/2", area_sqft=1369.0))
    con.execute("UPDATE listings SET area_unit_assumed=1, detail_fetched=1 WHERE source_id='7346'")
    con.execute("UPDATE listings SET detail_fetched=1 WHERE source_id='1111'")
    con.commit()

    page = ("<html><body><table><tr><td class='test'>Land area :</td><td class='test1'>9.50</td></tr>"
            "<tr><td class='test'>Direction :</td><td class='test1'>Select Direction</td></tr>"
            "<tr><td class='test'>Date :</td><td class='test1'>2025-04-06</td></tr></table></body></html>")
    asked = []

    class F:
        delay = 0

        def get(self, url):
            asked.append(url)
            return page

    assert db.requeue_assumed(con, "gharghaderi") == 1
    done, failed = scrapers.enrich_details(con, F(), "gharghaderi", limit=10, only_assumed=True)
    assert (done, failed) == (1, 0) and asked == ["http://x/1"]              # the other listing was not touched
    row = con.execute("SELECT * FROM listings WHERE source_id='7346'").fetchone()
    assert row["area_sqft"] == pytest.approx(9.5 * 342.25)                   # 9.5 aana, not 9.5 sq ft
    assert row["price_npr"] == pytest.approx(1_300_000 * 9.5)                # ~Rs 1.2 crore total
    assert row["direction"] is None
    con.close()
